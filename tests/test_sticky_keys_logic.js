// SPDX-License-Identifier: MIT
// What the sticky keys indicator says for a reading, and how the indicator is
// wired: one window that takes no input and no focus, shown only in the
// Marshmallow compositor's native session, fed by the one subscription.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const load = require("./qml_js_loader");

const logic = load("standalone/StickyKeysLogic.js");
const facts = load("standalone/CompositorInputFacts.js");
const plain = value => JSON.parse(JSON.stringify(value));
const read = file => fs.readFileSync(path.join(__dirname, "../companion-shell", file), "utf8");
// What the pill would show for a reading, in order.
const texts = sticky => plain(logic.entries(sticky)).map(entry => entry.text);

test("nothing is shown while sticky keys is off or holds nothing", () => {
    for (const sticky of [null, undefined, 7, "shift", [], {}, facts.stickyOff(), {enabled: true, latched: [], locked: []},
                          {enabled: false, latched: ["shift"], locked: ["ctrl"]}, {enabled: "true", latched: ["shift"]},
                          {enabled: true}, {enabled: true, latched: "shift", locked: null}, {enabled: true, latched: ["fn", "a", 3]}]) {
        assert.deepEqual(plain(logic.entries(sticky)), [], JSON.stringify(sticky));
        assert.equal(logic.shown(sticky), false);
        assert.equal(logic.summary(sticky), "");
        assert.equal(logic.signature(sticky), "");
    }
});

test("a list that is not a JavaScript array is still read by index", () => {
    // A QML property can hand a list over as a list value: it has a length
    // and indexes, but Array.isArray() says no and it may have no indexOf.
    const listValue = names => {
        const value = {length: names.length};
        names.forEach((name, index) => { value[index] = name; });
        return value;
    };
    const sticky = {enabled: true, latched: listValue(["shift"]), locked: listValue(["ctrl"])};
    assert.deepEqual(texts(sticky), ["Shift", "Ctrl 고정"]);
    assert.equal(logic.summary(sticky), "고정 키: Shift 눌림, Ctrl 고정");
    // A string has a length and indexes too, and names nothing.
    assert.deepEqual(texts({enabled: true, latched: "shift", locked: "ctrl"}), []);
});

test("a latched modifier shows its key cap and a locked one says so", () => {
    const sticky = {enabled: true, latched: ["shift"], locked: ["ctrl"]};
    assert.deepEqual(plain(logic.entries(sticky)), [
        {name: "shift", label: "Shift", locked: false, text: "Shift"},
        {name: "ctrl", label: "Ctrl", locked: true, text: "Ctrl 고정"},
    ]);
    assert.equal(logic.shown(sticky), true);
    assert.equal(logic.summary(sticky), "고정 키: Shift 눌림, Ctrl 고정");
    assert.equal(logic.summary({enabled: true, latched: ["alt"], locked: []}), "고정 키: Alt 눌림");
    assert.equal(logic.summary({enabled: true, latched: [], locked: ["super"]}), "고정 키: Super 고정");
});

test("mouse keys tell a button that is kept down and a button other than the left one", () => {
    const mouse = (button, held) => ({enabled: true, button, held});
    const shown = reading => plain(logic.entries(null, reading)).map(entry => entry.text);
    // On, with the left button chosen and nothing kept down: nothing to tell.
    for (const reading of [null, undefined, 7, "left", [], {}, facts.mouseOff(), mouse("left", []), {enabled: true},
                           {enabled: false, button: "right", held: ["left"]}, {enabled: "true", button: "right", held: ["left"]},
                           mouse("left", "left"), mouse("wheel", ["wheel", 3, null])]) {
        assert.deepEqual(plain(logic.entries(null, reading)), [], JSON.stringify(reading));
        assert.equal(logic.shown(null, reading), false);
        assert.equal(logic.summary(null, reading), "");
        assert.equal(logic.signature(null, reading), "");
    }
    assert.deepEqual(plain(logic.entries(null, mouse("left", ["left"]))),
                     [{name: "mouse-left", label: "왼쪽 버튼", locked: true, mouse: true, text: "왼쪽 버튼 고정"}]);
    assert.deepEqual(plain(logic.entries(null, mouse("right", []))),
                     [{name: "mouse-right", label: "오른쪽 버튼", locked: false, mouse: true, text: "오른쪽 버튼"}]);
    assert.deepEqual(shown(mouse("middle", [])), ["가운데 버튼"]);
    // A chosen button that is also kept down is told once, as kept down.
    assert.deepEqual(shown(mouse("right", ["right"])), ["오른쪽 버튼 고정"]);
    // Buttons come in the compositor's order whatever order they arrive in.
    assert.deepEqual(shown(mouse("middle", ["right", "left"])), ["왼쪽 버튼 고정", "가운데 버튼", "오른쪽 버튼 고정"]);
    assert.deepEqual(plain(logic.buttons).map(pair => pair[0]), plain(facts.buttonNames));
    assert.equal(logic.shown(null, mouse("right", [])), true);
    assert.equal(logic.summary(null, mouse("right", [])), "마우스 키: 오른쪽 버튼 선택");
    assert.equal(logic.summary(null, mouse("right", ["left"])), "마우스 키: 왼쪽 버튼 고정, 오른쪽 버튼 선택");
    // A list value that is not a JavaScript array is read by index here too.
    assert.deepEqual(shown(mouse("left", {length: 1, 0: "middle"})), ["가운데 버튼 고정"]);
});

test("held modifiers come first and mouse keys after them, in one pill", () => {
    const sticky = {enabled: true, latched: ["shift"], locked: ["ctrl"]};
    const mouse = {enabled: true, button: "right", held: ["left"]};
    assert.deepEqual(plain(logic.entries(sticky, mouse)).map(entry => entry.text),
                     ["Shift", "Ctrl 고정", "왼쪽 버튼 고정", "오른쪽 버튼"]);
    assert.equal(logic.summary(sticky, mouse), "고정 키: Shift 눌림, Ctrl 고정. 마우스 키: 왼쪽 버튼 고정, 오른쪽 버튼 선택");
    assert.equal(logic.signature(sticky, mouse), "shift+ctrl!+mouse-left!+mouse-right");
    // Either reading alone gives what it gave before.
    assert.deepEqual(plain(logic.entries(sticky, null)), plain(logic.entries(sticky)));
    assert.equal(logic.summary(sticky, facts.mouseOff()), "고정 키: Shift 눌림, Ctrl 고정");
    assert.equal(logic.signature(sticky, undefined), "shift+ctrl!");
    // A new hold changes the signature; the pointer moving never reaches here.
    assert.notEqual(logic.signature(null, {enabled: true, button: "left", held: ["left"]}),
                    logic.signature(null, {enabled: true, button: "left", held: []}));
});

test("modifiers come in the compositor's order whatever order they arrive in", () => {
    const sticky = {enabled: true, latched: ["hyper", "altgr", "shift"], locked: ["meta", "super", "alt", "ctrl"]};
    assert.deepEqual(texts(sticky), ["Shift", "Ctrl 고정", "Alt 고정", "Super 고정", "AltGr", "Meta 고정", "Hyper"]);
    // The indicator names exactly the modifiers the reader can report.
    assert.deepEqual(plain(logic.modifiers).map(pair => pair[0]), plain(facts.modifierNames));
    assert.equal(new Set(plain(logic.modifiers).map(pair => pair[1])).size, logic.modifiers.length);
    // A name in both lists is shown once, as locked.
    assert.deepEqual(texts({enabled: true, latched: ["shift"], locked: ["shift"]}), ["Shift 고정"]);
    // Only modifier names are ever shown, never an ordinary key.
    assert.deepEqual(plain(logic.entries({enabled: true, latched: ["a", "KEY_A", "Shift", "enter"], locked: ["space"]})), []);
});

test("the signature changes only when what is held changes", () => {
    const one = logic.signature({enabled: true, latched: ["shift"], locked: []});
    assert.equal(one, logic.signature({enabled: true, latched: ["shift", "shift"], locked: [], extra: 1}));
    const others = [{enabled: true, latched: [], locked: ["shift"]}, {enabled: true, latched: ["ctrl"], locked: []},
                    {enabled: true, latched: ["shift", "ctrl"], locked: []}, facts.stickyOff()];
    const seen = new Set([one]);
    for (const sticky of others) {
        const signature = logic.signature(sticky);
        assert.equal(seen.has(signature), false, JSON.stringify(sticky));
        seen.add(signature);
    }
});

test("what the reader hands over is what the indicator shows", () => {
    const record = facts.event('{"event":"sticky_keys","enabled":true,"latched":["shift"],"locked":["ctrl"]}');
    assert.deepEqual(texts(record.sticky), ["Shift", "Ctrl 고정"]);
    assert.equal(logic.shown(facts.event('{"event":"sticky_keys","enabled":true,"latched":[],"locked":[]}').sticky), false);
    assert.equal(logic.shown(facts.stickyStatus('{"ok":true}')), false);
});

test("the indicator only tells: no input, no focus, and still under reduced motion", () => {
    const indicator = read("standalone/StickyKeysIndicator.qml");
    assert.match(indicator, /visible: shown\n/);
    assert.match(indicator, /readonly property var entries: Logic\.entries\(sticky, mouse\)/);
    assert.match(indicator, /readonly property string summary: Logic\.summary\(sticky, mouse\)/);
    assert.match(indicator, /readonly property string signature: Logic\.signature\(sticky, mouse\)/);
    assert.match(indicator, /Accessible\.role: Accessible\.StaticText\n\s+Accessible\.name: summary\n/);
    assert.match(indicator, /readonly property bool motionAllowed: theme\.motionEnabled === true && theme\.reducedMotion !== true/);
    assert.match(indicator, /if \(signature !== "" && motionAllowed\) arrival\.restart\(\);\s+else settle\(\);/);
    // Nothing in it can be pressed, hovered, focused or typed into.
    assert.equal(/MouseArea|TapHandler|HoverHandler|DragHandler|PointHandler|WheelHandler|Button|Keys\.|forceActiveFocus|focus: true|Shortcut/.test(indicator),
                 false);
    assert.equal(/Quickshell|Process|console\./.test(indicator), false, "the pill itself starts and logs nothing");

    const host = read("standalone/StickyKeysHost.qml");
    // One layer surface: empty input region, never focused, no space taken from windows.
    assert.equal(host.split("PanelWindow {").length - 1, 1);
    assert.match(host, /mask: Region \{\}\n/);
    assert.match(host, /WlrLayershell\.keyboardFocus: WlrKeyboardFocus\.None\n/);
    assert.match(host, /exclusionMode: ExclusionMode\.Ignore\n/);
    assert.match(host, /WlrLayershell\.layer: WlrLayer\.Overlay\n/);
    assert.match(host, /color: "transparent"\n/);
    assert.match(host, /visible: pill\.shown && host\.targetScreen !== null\n/);
    assert.equal(/OnDemand|Exclusive\b|exclusiveZone|Process|console\./.test(host), false);
    // In the upper part of the screen; 화면 자판 is anchored to the bottom edge
    // and never taller than 60% of the screen.
    assert.match(host, /anchors\.top: true\n/);
    assert.equal(/anchors\.bottom|bottom: true/.test(host), false);
    const keyboard = read("standalone/TouchKeyboardHost.qml");
    assert.match(keyboard, /anchors \{ left: true; right: true; bottom: true \}/);
    assert.match(keyboard, /\(host\.targetScreen \? host\.targetScreen\.height : 480\) \* 0\.6\)/);
    assert.match(keyboard, /readonly property alias input: reported\n/);
});

test("the shell shows it only in the Marshmallow session and keeps one subscription", () => {
    const shell = read("shell.qml");
    assert.match(shell, /id: stickyKeysChoice\s+active: root\.standaloneMode && Quickshell\.env\("MARSHMALLOW_COMPOSITOR"\) === "marshmallow"\s+source: Quickshell\.shellPath\("standalone\/StickyKeysHost\.qml"\)/);
    // The shell's own reader runs only while 화면 자판's does not.
    assert.match(shell, /readonly property bool keyboardReadsInput: touchKeyboardChoice\.status !== Loader\.Error\s+&& TouchKeyboardPolicy\.needsInput\(palette\.touchKeyboardMode, palette\.touchKeyboardAutoShow === true\)/);
    assert.match(shell, /StandaloneUi\.CompositorInputState \{\s+id: stickyKeysReader\s+wanted: root\.standaloneMode && palette\.settingsLoaded && !root\.keyboardReadsInput\s+\}/);
    assert.match(shell, /value: root\.keyboardReadsInput && touchKeyboardChoice\.item \? touchKeyboardChoice\.item\.input\.sticky : stickyKeysReader\.sticky/);
    // Mouse keys come from the same reader, whichever one is running.
    assert.match(shell, /property: "mouse"\s+value: root\.keyboardReadsInput && touchKeyboardChoice\.item \? touchKeyboardChoice\.item\.input\.mouse : stickyKeysReader\.mouse/);
    assert.match(read("standalone/StickyKeysHost.qml"), /sticky: host\.sticky\n\s+mouse: host\.mouse\n/);
    assert.equal(shell.split("CompositorInputState {").length - 1, 1);
    // The same rule decides in both places, with the same two settings.
    const control = read("standalone/TouchKeyboardControl.qml");
    assert.match(control, /readonly property bool needsInput: Policy\.needsInput\(mode, autoShow\)/);
    const policy = load("standalone/TouchKeyboardPolicy.js");
    for (const [mode, autoShow, keyboardReads] of [["auto", true, true], ["auto", false, true], ["on", true, true],
                                                   ["on", false, false], ["off", true, false], ["off", false, false]])
        assert.equal(policy.needsInput(mode, autoShow), keyboardReads, mode + " " + autoShow);
    // Every reader is the same component, so the client and its two requests are too.
    const users = fs.readdirSync(path.join(__dirname, "../companion-shell"), {recursive: true})
        .filter(file => /\.qml$/.test(file) && /CompositorInputState \{/.test(read(file))).sort();
    assert.deepEqual(users, ["shell.qml", "standalone/TouchKeyboardHost.qml"]);
    const start = read("start.sh");
    for (const file of ["StickyKeysLogic.js", "StickyKeysIndicator.qml", "StickyKeysHost.qml"])
        assert.ok(start.includes("standalone/" + file), file);
});
