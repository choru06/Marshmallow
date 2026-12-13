// SPDX-License-Identifier: MIT
// When the app keyboard is on, when it opens and closes by itself and when
// its corner button shows. The rules are pure; `Rig` below stands in for the
// QML around them (TouchKeyboardControl + TouchKeyboardState) so that whole
// sequences of use can be played.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const load = require("./qml_js_loader");

const policy = load("standalone/TouchKeyboardPolicy.js");
const plain = value => JSON.parse(JSON.stringify(value));
const read = file => fs.readFileSync(path.join(__dirname, "../companion-shell", file), "utf8");

// A touch-screen device in the default setting, unlocked, helper ready,
// nobody typing and the mouse used last.
const baseline = {mode: "auto", autoShow: true, available: true, tabletMode: false, touchPresent: true,
                  pointing: "pointer", textInputActive: false, locked: false, helperReady: true};

class Rig {
    constructor(inputs) {
        this.inputs = Object.assign({}, baseline, inputs);
        this.state = policy.initial();
        this.shown = false;
        this.timer = false;
        this.commits = 0;
        this.log = [];
        this.run("");
    }
    get usable() { return policy.enabled(this.inputs) && this.inputs.helperReady && !this.inputs.locked; }
    get shownBy() { return this.state.shownBy; }
    get button() { return policy.buttonVisible(this.inputs, this.shown); }
    run(event) {
        const result = policy.step(this.state, this.inputs, event);
        const effects = result.effects;
        assert.equal(effects.show && effects.hide, false, "never both at once");
        if (effects.show) {
            assert.ok(this.usable, "shown only while it can be on screen");
            assert.equal(this.shown, false, "shown only when hidden");
            this.shown = true;
            this.log.push("show");
        }
        if (effects.hide) {
            assert.equal(this.state.shownBy, "auto", "only a keyboard that opened by itself is closed");
            assert.equal(this.shown, true);
            this.shown = false;
            this.log.push("hide");
        }
        if (effects.commit) this.commits += 1;
        this.state = result.state;
        this.timer = this.state.grace;
        assert.equal(this.state.shownBy !== "", this.shown, "the rules know whether it is up");
        return effects;
    }
    // Inputs change. The keyboard itself closes when it may not be on screen.
    set(changes) {
        Object.assign(this.inputs, changes);
        if (this.shown && !this.usable) {
            this.shown = false;
            this.run("hidden");
        } else this.run("");
        return this;
    }
    // The corner button or an IPC request.
    open() {
        assert.ok(this.usable);
        this.shown = true;
        this.run("shown");
        return this;
    }
    // The keyboard's own close key or an IPC request.
    close() {
        this.shown = false;
        this.run("hidden");
        return this;
    }
    // The hide timer runs out.
    tick() {
        assert.ok(this.timer, "the timer is running");
        this.run("grace");
        return this;
    }
}
const touch = {pointing: "touch"};
const focus = {textInputActive: true};
const blur = {textInputActive: false};

test("the three modes decide whether there is a keyboard at all", () => {
    for (const available of [true, false])
        for (const touchPresent of [true, false]) {
            const inputs = Object.assign({}, baseline, {available, touchPresent});
            assert.equal(policy.enabled(Object.assign({}, inputs, {mode: "on"})), true, "on is always on");
            assert.equal(policy.enabled(Object.assign({}, inputs, {mode: "off"})), false);
            assert.equal(policy.enabled(Object.assign({}, inputs, {mode: "auto"})), available && touchPresent,
                         "auto follows the touch screen, and is off while the compositor does not say");
        }
    // "On" does not depend on anything else, so it also works with a mouse or a switch device.
    assert.equal(policy.enabled({mode: "on"}), true);
    for (const junk of [undefined, null, "", "AUTO", "always", 1, true, {}, []])
        assert.equal(policy.enabled(Object.assign({}, baseline, {mode: junk})), false, "an unknown mode is off: " + String(junk));
    assert.deepEqual(plain(policy.modes), ["auto", "on", "off"]);
});

test("the compositor's report is asked for only when something follows it", () => {
    assert.equal(policy.needsInput("auto", true), true);
    assert.equal(policy.needsInput("auto", false), true, "auto needs to know about the touch screen");
    assert.equal(policy.needsInput("on", true), true);
    assert.equal(policy.needsInput("on", false), false);
    assert.equal(policy.needsInput("off", true), false);
    assert.equal(policy.needsInput(undefined, true), false);
    assert.equal(policy.needsInput("on", "yes"), false);
});

test("without the report its values count as no touch and no text field", () => {
    const blind = policy.facts(Object.assign({}, baseline, {available: false, tabletMode: true, pointing: "touch", textInputActive: true}));
    assert.deepEqual(plain(blind), {mode: "auto", autoShow: true, available: false, tabletMode: false, touchPresent: false,
                                    pointing: "pointer", textInputActive: false, locked: false, helperReady: true});
    assert.deepEqual(plain(policy.facts(null)), {mode: "off", autoShow: false, available: false, tabletMode: false, touchPresent: false,
                                                  pointing: "pointer", textInputActive: false, locked: false, helperReady: false});
    assert.equal(policy.facts(Object.assign({}, baseline, {pointing: "wand"})).pointing, "pointer");
    assert.equal(policy.facts(Object.assign({}, baseline, {pointing: "pen"})).pointing, "pen");
    assert.equal(policy.touching(Object.assign({}, baseline, {pointing: "pen"})), false, "a pen is not touch use");
    assert.equal(policy.touching(Object.assign({}, baseline, {tabletMode: true})), true);
    // Checked copies are stable: checking twice changes nothing.
    const once = policy.facts(Object.assign({}, baseline, touch, focus));
    assert.deepEqual(plain(policy.facts(once)), plain(once));
});

test("the corner button: always with on, only during touch use with auto", () => {
    const on = Object.assign({}, baseline, {mode: "on"});
    assert.equal(policy.buttonVisible(on, false), true, "on: there with a mouse too");
    assert.equal(policy.buttonVisible(Object.assign({}, on, {available: false, touchPresent: false}), false), true,
                 "on: as before, without any report from the compositor");
    assert.equal(policy.buttonVisible(baseline, false), false, "auto: a mouse user gets no floating button");
    assert.equal(policy.buttonVisible(Object.assign({}, baseline, touch), false), true);
    assert.equal(policy.buttonVisible(Object.assign({}, baseline, {tabletMode: true}), false), true);
    assert.equal(policy.buttonVisible(Object.assign({}, baseline, {pointing: "pen"}), false), false);
    // The conditions of the keyboard itself hold in every mode.
    for (const mode of ["on", "auto"]) {
        const using = Object.assign({}, baseline, touch, {mode});
        assert.equal(policy.buttonVisible(using, false), true);
        assert.equal(policy.buttonVisible(using, true), false, "hidden while the keyboard is up");
        assert.equal(policy.buttonVisible(Object.assign({}, using, {helperReady: false}), false), false);
        assert.equal(policy.buttonVisible(Object.assign({}, using, {locked: true}), false), false);
    }
    assert.equal(policy.buttonVisible(Object.assign({}, baseline, touch, {mode: "off"}), false), false);
    assert.equal(policy.buttonVisible(Object.assign({}, baseline, touch, {touchPresent: false}), false), false,
                 "auto without a touch screen is off");
});

test("tapping a text field opens the keyboard", () => {
    const rig = new Rig();
    rig.set(touch);
    assert.equal(rig.shown, false, "touching alone opens nothing");
    assert.equal(rig.button, true);
    rig.set(focus);
    assert.equal(rig.shown, true);
    assert.equal(rig.shownBy, "auto");
    assert.equal(rig.button, false);
    // The compositor reports both in one event when the first touch lands in a field.
    const both = new Rig().set(Object.assign({}, touch, focus));
    assert.equal(both.shownBy, "auto");
    // In tablet mode the pointing device does not matter.
    assert.equal(new Rig({tabletMode: true}).set(focus).shownBy, "auto");
});

test("a text field focused with the mouse opens nothing, until touch use begins", () => {
    const rig = new Rig().set(focus);
    assert.equal(rig.shown, false);
    assert.equal(rig.button, false);
    rig.set(touch);
    assert.equal(rig.shownBy, "auto", "touch use began while the field had focus");
    const folded = new Rig().set(focus).set({tabletMode: true});
    assert.equal(folded.shownBy, "auto", "so does folding into a tablet");
    const pen = new Rig().set(focus).set({pointing: "pen"});
    assert.equal(pen.shown, false);
});

test("it closes by itself a moment after the field loses focus", () => {
    const rig = new Rig().set(touch).set(focus);
    rig.set(blur);
    assert.equal(rig.shown, true, "not at once");
    assert.equal(rig.timer, true);
    rig.tick();
    assert.equal(rig.shown, false);
    assert.equal(rig.timer, false);
    assert.deepEqual(rig.log, ["show", "hide"]);
    assert.ok(policy.hideGraceMs >= 200 && policy.hideGraceMs <= 1000);
});

test("moving from one field to the next does not make it flicker", () => {
    const rig = new Rig().set(touch).set(focus);
    for (let hop = 0; hop < 3; hop++) {
        rig.set(blur);
        assert.equal(rig.timer, true);
        rig.set(focus);
        assert.equal(rig.timer, false, "the next field stops the timer");
        assert.equal(rig.shownBy, "auto");
    }
    assert.deepEqual(rig.log, ["show"]);
    // A timer that fires late, after the next field has focus, closes nothing.
    rig.run("grace");
    assert.equal(rig.shown, true);
    // Other changes while the timer runs neither close it early nor restart the wait.
    rig.set(blur).set({pointing: "pointer"}).set(touch);
    assert.equal(rig.shown, true);
    assert.equal(rig.timer, true);
    rig.tick();
    assert.equal(rig.shown, false);
});

test("a keyboard the user opened is never closed for them", () => {
    const rig = new Rig().set(touch).open();
    assert.equal(rig.shownBy, "manual");
    rig.set(focus).set(blur);
    assert.equal(rig.timer, false);
    rig.run("grace");
    rig.set({pointing: "pointer"}).set(focus).set(blur).set({tabletMode: true}).set({tabletMode: false});
    assert.equal(rig.shown, true);
    assert.deepEqual(rig.log, []);
    // Asking for a keyboard that had opened by itself makes it the user's.
    const asked = new Rig().set(touch).set(focus);
    asked.run("shown");
    assert.equal(asked.shownBy, "manual");
    asked.set(blur);
    assert.equal(asked.timer, false);
    assert.equal(asked.shown, true);
});

test("closing it by hand is respected until a field gains focus anew", () => {
    const rig = new Rig().set(touch).set(focus).close();
    assert.equal(rig.shown, false);
    assert.equal(rig.button, true, "the button is the way back for the same field");
    // Nothing reopens it while the same field keeps focus.
    rig.set({pointing: "pointer"}).set(touch).set({tabletMode: true}).set({tabletMode: false});
    rig.set({helperReady: false}).set({helperReady: true}).set({locked: true}).set({locked: false});
    assert.equal(rig.shown, false);
    assert.deepEqual(rig.log, ["show"]);
    // The next focus is a new decision.
    rig.set(blur).set(focus);
    assert.equal(rig.shownBy, "auto");
    assert.deepEqual(rig.log, ["show", "show"]);
    // A keyboard closed by hand with no field in focus holds nothing back.
    const idle = new Rig().set(touch).open().close();
    idle.set(focus);
    assert.equal(idle.shownBy, "auto");
});

test("it never opens while locked, and opens after unlocking if it is still wanted", () => {
    const rig = new Rig({locked: true}).set(touch).set(focus);
    assert.equal(rig.shown, false);
    assert.equal(rig.button, false);
    rig.set({locked: false});
    assert.equal(rig.shownBy, "auto", "the focus arrived just before the shell knew it was unlocked");
    // Locking closes it (the keyboard does that itself) and the field's focus ends.
    rig.set({locked: true});
    assert.equal(rig.shown, false);
    rig.set(blur);
    rig.set({locked: false});
    assert.equal(rig.shown, false, "nothing is owed from before the lock");
    rig.set(focus);
    assert.equal(rig.shownBy, "auto");
    // What was owed is dropped when the moment has passed.
    for (const passed of [blur, {pointing: "pointer"}, {autoShow: false}, {mode: "off"}, {touchPresent: false}, {available: false}]) {
        const late = new Rig({locked: true}).set(touch).set(focus).set(passed).set({locked: false});
        assert.equal(late.shown, false, JSON.stringify(passed));
        assert.deepEqual(late.log, []);
    }
});

test("a helper that is still starting only delays it", () => {
    const rig = new Rig({helperReady: false}).set(touch).set(focus);
    assert.equal(rig.shown, false);
    rig.set({helperReady: true});
    assert.equal(rig.shownBy, "auto");
    // A helper that goes away takes the keyboard with it; it is not reopened for the same field.
    rig.set({helperReady: false});
    assert.equal(rig.shown, false);
    rig.set({helperReady: true});
    assert.equal(rig.shown, false);
    rig.set(blur).set(focus);
    assert.equal(rig.shownBy, "auto");
});

test("a syllable being composed ends whenever a field gains or loses focus", () => {
    const rig = new Rig({mode: "on", autoShow: false}).open();
    assert.equal(rig.commits, 0);
    rig.set(focus);
    assert.equal(rig.commits, 1);
    rig.set(blur);
    assert.equal(rig.commits, 2);
    rig.set(focus).set(blur).set(focus);
    assert.equal(rig.commits, 5);
    // Nothing else ends it.
    rig.set(touch).set({tabletMode: true}).set({pointing: "pen"}).set({locked: true}).set({locked: false});
    rig.run("grace");
    assert.equal(rig.commits, 5);
    // Also while the keyboard is closed or opened by itself.
    const auto = new Rig().set(touch).set(focus).set(blur).set(focus);
    assert.equal(auto.commits, 3);
});

test("with the automatic part switched off it only opens and closes by hand", () => {
    const rig = new Rig({autoShow: false}).set(touch).set(focus);
    assert.equal(rig.shown, false);
    assert.equal(rig.button, true, "the button still follows touch use");
    rig.open().set(blur);
    assert.equal(rig.timer, false);
    assert.equal(rig.shown, true);
    // Switching it off while a keyboard is up leaves that keyboard to the user.
    const live = new Rig().set(touch).set(focus);
    live.set({autoShow: false});
    assert.equal(live.shownBy, "manual");
    live.set(blur);
    assert.equal(live.timer, false);
    assert.equal(live.shown, true);
    // Switching it on does not act on a focus that is already there.
    const later = new Rig({autoShow: false}).set(touch).set(focus).set({autoShow: true});
    assert.equal(later.shown, false);
    later.set(blur).set(focus);
    assert.equal(later.shownBy, "auto");
});

test("on works as before without the compositor's report, and by itself with it", () => {
    const blind = new Rig({mode: "on", available: false, touchPresent: false});
    assert.equal(blind.button, true);
    blind.set(Object.assign({}, touch, focus));
    assert.equal(blind.shown, false, "nothing to follow");
    blind.open().set(blur);
    assert.equal(blind.shown, true);
    assert.equal(blind.timer, false);
    // No touch screen at all, but the report is there: a mouse user never sees it open by itself.
    const mouse = new Rig({mode: "on", touchPresent: false}).set(focus);
    assert.equal(mouse.shown, false);
    assert.equal(mouse.button, true);
    const sighted = new Rig({mode: "on"}).set(touch).set(focus);
    assert.equal(sighted.shownBy, "auto");
    sighted.set(blur).tick();
    assert.equal(sighted.shown, false);
});

test("auto goes away with the touch screen and off shows nothing", () => {
    const rig = new Rig().set(touch).set(focus);
    assert.equal(rig.shown, true);
    rig.set({touchPresent: false});
    assert.equal(rig.shown, false, "the keyboard is retired with the setting");
    assert.equal(rig.button, false);
    rig.set({touchPresent: true});
    assert.equal(rig.shown, false);
    rig.set(blur).set(focus);
    assert.equal(rig.shownBy, "auto");
    const off = new Rig({mode: "off"}).set(touch).set(focus).set(blur).set(focus);
    assert.equal(off.shown, false);
    assert.equal(off.button, false);
    assert.deepEqual(off.log, []);
    // The report going away (an older compositor) turns auto off.
    const gone = new Rig().set(touch).set(focus).set({available: false});
    assert.equal(gone.shown, false);
    assert.equal(policy.enabled(gone.inputs), false);
});

test("what the outside sees is one small record", () => {
    const rig = new Rig().set(touch);
    assert.deepEqual(plain(policy.view(rig.state, rig.inputs)), {enabled: true, visible: false, shownBy: "", buttonVisible: true});
    rig.set(focus);
    assert.deepEqual(plain(policy.view(rig.state, rig.inputs)), {enabled: true, visible: true, shownBy: "auto", buttonVisible: false});
    rig.run("shown");
    assert.deepEqual(plain(policy.view(rig.state, rig.inputs)), {enabled: true, visible: true, shownBy: "manual", buttonVisible: false});
    assert.deepEqual(plain(policy.view(null, null)), {enabled: false, visible: false, shownBy: "", buttonVisible: false});
});

test("junk states and events are read as nothing", () => {
    assert.deepEqual(plain(policy.initial()), {shownBy: "", owed: false, suppressed: false, grace: false, active: false, touching: false});
    for (const junk of [null, undefined, 7, "auto", [], {shownBy: "someone", owed: 1, suppressed: "yes", grace: {}, active: "true", touching: 1}]) {
        const result = policy.step(junk, baseline, "");
        assert.deepEqual(plain(result.state), plain(policy.initial()), JSON.stringify(junk));
        assert.deepEqual(plain(result.effects), {show: false, hide: false, commit: false});
    }
    for (const event of [undefined, null, "", "show", "hide", "SHOWN", 7, {}]) {
        const result = policy.step(policy.initial(), Object.assign({}, baseline, touch), event);
        assert.deepEqual(plain(result.state), Object.assign(plain(policy.initial()), {touching: true}), String(event));
    }
    // A step never changes what it was given.
    const before = policy.initial();
    const inputs = Object.assign({}, baseline, touch, focus);
    const copy = plain(inputs);
    policy.step(before, inputs, "");
    assert.deepEqual(plain(before), plain(policy.initial()));
    assert.deepEqual(plain(inputs), copy);
});

test("no sequence of use breaks the promises", () => {
    // A small fixed-seed generator: the walk is the same on every run.
    let seed = 20261213;
    const random = bound => {
        seed = (seed * 1103515245 + 12345) & 0x7fffffff;
        return seed % bound;
    };
    const toggles = ["tabletMode", "touchPresent", "textInputActive", "locked", "helperReady", "autoShow", "available"];
    for (let walk = 0; walk < 60; walk++) {
        const rig = new Rig({mode: ["auto", "on", "off"][walk % 3]});
        let closedByHand = false;
        for (let move = 0; move < 400; move++) {
            const before = {shown: rig.shown, by: rig.shownBy, log: rig.log.length, active: policy.facts(rig.inputs).textInputActive};
            const choice = random(14);
            if (choice < 7) rig.set({[toggles[choice]]: !rig.inputs[toggles[choice]]});
            else if (choice === 7) rig.set({pointing: ["pointer", "touch", "pen"][random(3)]});
            else if (choice === 8) rig.set({mode: ["auto", "on", "off"][random(3)]});
            else if (choice === 9 && rig.usable && !rig.shown) rig.open();
            else if (choice === 10 && rig.shown) rig.close();
            else if (choice === 11 && rig.timer) rig.tick();
            else rig.run(choice === 12 ? "grace" : "");
            const facts = policy.facts(rig.inputs);
            // Rig.run already checked: never shown while locked, without a
            // helper or with the setting off, and only an automatic keyboard is hidden.
            if (rig.shown) assert.ok(rig.usable, "walk " + walk + " move " + move);
            if (before.by === "manual" && rig.usable && choice !== 10)
                assert.equal(rig.shown, true, "a manual keyboard stays: walk " + walk + " move " + move);
            assert.equal(rig.timer, rig.shownBy === "auto" && !facts.textInputActive,
                         "the timer runs exactly while an automatic keyboard has no field: walk " + walk + " move " + move);
            // Closed by hand with a field in focus: nothing reopens it until a new focus.
            if (choice === 10 && before.shown) closedByHand = facts.textInputActive;
            else if (!facts.textInputActive) closedByHand = false;
            else if (closedByHand && rig.log.length > before.log && rig.log[rig.log.length - 1] === "show")
                assert.equal(before.active, false, "reopened for the same field: walk " + walk + " move " + move);
            if (rig.shownBy !== "") closedByHand = false;
            if (!policy.enabled(rig.inputs)) assert.equal(rig.button, false);
        }
    }
});

test("the setting is a mode, automatic by default, and an old switch that was on stays on", () => {
    const schema = load("SettingsSchema.js");
    const defaults = schema.normalize({});
    assert.equal(defaults.touchKeyboardMode, "auto");
    assert.equal(defaults.touchKeyboardAutoShow, true);
    for (const mode of policy.modes) assert.equal(schema.normalize({touchKeyboardMode: mode}).touchKeyboardMode, mode);
    for (const invalid of ["AUTO", "always", "", null, true, 1, {}, []])
        assert.equal(schema.normalize({touchKeyboardMode: invalid}).touchKeyboardMode, "auto", String(invalid));
    for (const invalid of ["false", 0, null, {}, []])
        assert.equal(schema.normalize({touchKeyboardAutoShow: invalid}).touchKeyboardAutoShow, true, String(invalid));
    assert.equal(schema.normalize({touchKeyboardAutoShow: false}).touchKeyboardAutoShow, false);
    // Settings saved before there was a mode.
    assert.equal(schema.normalize({touchKeyboardEnabled: true}).touchKeyboardMode, "on");
    assert.equal(schema.normalize({touchKeyboardEnabled: false}).touchKeyboardMode, "auto",
                 "the old default cannot be told from a choice, so it becomes the new default");
    assert.equal(schema.normalize({touchKeyboardEnabled: "true"}).touchKeyboardMode, "auto");
    // A stored mode always wins over the old switch.
    for (const mode of policy.modes)
        for (const legacy of [true, false])
            assert.equal(schema.normalize({touchKeyboardMode: mode, touchKeyboardEnabled: legacy}).touchKeyboardMode, mode);
    // The old switch is still written, in step with the mode, for an older shell.
    for (const mode of policy.modes) assert.equal(schema.normalize({touchKeyboardMode: mode}).touchKeyboardEnabled, mode === "on");
    // Normalizing what was normalized changes nothing.
    for (const stored of [{}, {touchKeyboardEnabled: true}, {touchKeyboardMode: "off"}, {touchKeyboardMode: "auto", touchKeyboardAutoShow: false}]) {
        const once = schema.normalize(stored);
        const twice = schema.normalize(once);
        for (const key of ["touchKeyboardMode", "touchKeyboardEnabled", "touchKeyboardAutoShow"]) assert.equal(twice[key], once[key], key);
    }
});

test("an edit through the old switch still lands, and the mode is never part of a saved look", () => {
    const schema = load("SettingsSchema.js");
    assert.equal(schema.normalizePatch({touchKeyboardEnabled: true}).touchKeyboardMode, "on");
    assert.equal(schema.normalizePatch({touchKeyboardEnabled: false}).touchKeyboardMode, "off", "switching it off by hand is a choice");
    assert.equal(Object.hasOwn(schema.normalizePatch({touchKeyboardEnabled: "yes"}), "touchKeyboardMode"), false);
    assert.equal(schema.normalizePatch({touchKeyboardEnabled: true, touchKeyboardMode: "auto"}).touchKeyboardMode, "auto");
    assert.equal(Object.hasOwn(schema.normalizePatch({memo: "x"}), "touchKeyboardMode"), false);
    // The way Config merges a patch into the saved snapshot.
    const merged = (saved, patch) => schema.normalize(Object.assign({}, schema.normalize(saved), schema.normalizePatch(patch)));
    assert.equal(merged({touchKeyboardMode: "auto"}, {touchKeyboardEnabled: true}).touchKeyboardMode, "on");
    assert.equal(merged({touchKeyboardMode: "on"}, {touchKeyboardEnabled: false}).touchKeyboardMode, "off");
    assert.equal(merged({touchKeyboardEnabled: true}, {touchKeyboardMode: "auto"}).touchKeyboardMode, "auto");
    assert.equal(merged({touchKeyboardEnabled: true}, {touchKeyboardMode: "auto"}).touchKeyboardEnabled, false);
    assert.equal(merged({touchKeyboardEnabled: true}, {memo: "x"}).touchKeyboardMode, "on");
    for (const key of ["touchKeyboardMode", "touchKeyboardAutoShow", "touchKeyboardEnabled"]) {
        assert.equal(schema.profileKeys.includes(key), false, key);
        assert.equal(schema.behaviourKeys.includes(key), false, key);
        const exported = JSON.parse(schema.exportProfile(schema.normalize({touchKeyboardMode: "on", touchKeyboardAutoShow: false}))).settings;
        assert.equal(Object.hasOwn(exported, key), false, key);
    }
});

test("the QML around the rules is wired the way the rules expect", () => {
    const control = read("standalone/TouchKeyboardControl.qml");
    // Every input of the rules is handed over, and nothing typed is.
    for (const input of ["mode", "autoShow", "available", "tabletMode", "touchPresent", "pointing", "textInputActive", "locked", "helperReady"])
        assert.match(control, new RegExp("\\n        " + input + ": "), input);
    assert.match(control, /interval: control\.graceMs/);
    assert.match(control, /property int graceMs: Policy\.hideGraceMs/);
    assert.match(control, /if \(effects\.commit\) keyboard\.commitComposition\(\);/);
    assert.equal(/\.press\(|composition\b|console\./.test(control), false);
    const host = read("standalone/TouchKeyboardHost.qml");
    // The helper runs only while the setting's effective state is on.
    assert.match(host, /TouchKeyboardState \{\s+id: keys\s+wanted: presence\.active/);
    assert.match(host, /CompositorInputState \{\s+id: reported\s+wanted: presence\.needsInput/);
    assert.match(host, /inputFacts: reported\.facts/);
    assert.match(host, /mode: host\.theme \? host\.theme\.touchKeyboardMode : "off"/);
    assert.match(host, /autoShow: !!host\.theme && host\.theme\.touchKeyboardAutoShow === true/);
    assert.match(host, /function request\(action\) \{ return presence\.request\(action\); \}/);
    assert.match(host, /visible: presence\.buttonVisible && host\.targetScreen !== null/);
    // No window exists while the setting leaves the keyboard off.
    assert.equal(host.split("active: host.theme !== null && presence.active").length - 1, 2);
    const shell = read("shell.qml");
    assert.match(shell, /active: root\.standaloneMode && palette\.settingsLoaded && palette\.touchKeyboardMode !== "off"\s+source: Quickshell\.shellPath\("standalone\/TouchKeyboardHost\.qml"\)/);
    const start = read("start.sh");
    for (const file of ["TouchKeyboardPolicy.js", "TouchKeyboardControl.qml", "CompositorInputFacts.js", "CompositorInputState.qml"])
        assert.ok(start.includes("standalone/" + file), file);
});
