// SPDX-License-Identifier: MIT
// Which reduced-motion action the standalone shell asks the Marshmallow
// compositor for, without Qt.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const load = require("./qml_js_loader");
const logic = load("standalone/ReducedMotionLogic.js");
const plain = value => JSON.parse(JSON.stringify(value));

test("only the Marshmallow compositor of a standalone session is asked", () => {
    assert.equal(logic.supported(true, "marshmallow"), true);
    for (const compositor of ["", "kwin", "hyprland", "niri", "wayfire", "labwc", "ext-toplevel", "Marshmallow"])
        assert.equal(logic.supported(true, compositor), false, compositor);
    assert.equal(logic.supported(false, "marshmallow"), false);
    assert.equal(logic.supported(undefined, "marshmallow"), false);
    assert.equal(logic.supported("1", "marshmallow"), false);
});

test("either motion setting turns compositor animation off", () => {
    assert.equal(logic.wantedAction(true, true, true, false), "reduced-motion-off");
    assert.equal(logic.wantedAction(true, true, true, true), "reduced-motion-on");
    assert.equal(logic.wantedAction(true, true, false, false), "reduced-motion-on");
    assert.equal(logic.wantedAction(true, true, false, true), "reduced-motion-on");
});

test("the rule matches what the shell itself treats as no spatial motion", () => {
    const motion = load("motion.js");
    for (const animationsEnabled of [true, false]) {
        for (const reducedMotion of [true, false]) {
            const spatial = motion.resolve({animationsEnabled, reducedMotion}, "dock").spatial;
            assert.equal(logic.wantedAction(true, true, animationsEnabled, reducedMotion) === logic.onAction, !spatial,
                `animationsEnabled=${animationsEnabled} reducedMotion=${reducedMotion}`);
        }
    }
});

test("nothing is asked before the settings are read or on another compositor", () => {
    assert.equal(logic.wantedAction(true, false, true, true), "");
    assert.equal(logic.wantedAction(true, undefined, false, false), "");
    assert.equal(logic.wantedAction(false, true, true, true), "");
    assert.equal(logic.wantedAction(undefined, true, false, false), "");
});

test("the command is the compositor's msg client with one known action", () => {
    assert.deepEqual(plain(logic.command("marshmallow-compositor", logic.onAction)),
        ["marshmallow-compositor", "msg", "action", "reduced-motion-on"]);
    assert.deepEqual(plain(logic.command("/opt/mm/bin/marshmallow-compositor", logic.offAction)),
        ["/opt/mm/bin/marshmallow-compositor", "msg", "action", "reduced-motion-off"]);
    for (const action of ["", "toggle-reduced-motion", "quit", "reduced-motion-on\nquit", undefined])
        assert.equal(logic.command("marshmallow-compositor", action), null, String(action));
    for (const program of ["", null, undefined, 7, "bad\0name"])
        assert.equal(logic.command(program, logic.onAction), null, String(program));
});

test("only the compositor's own confirmation of that action counts", () => {
    assert.equal(logic.accepted({ok: true, message: "reduced-motion-on"}, "reduced-motion-on"), true);
    assert.equal(logic.accepted({ok: true, message: "reduced-motion-off"}, "reduced-motion-on"), false);
    assert.equal(logic.accepted({ok: true}, "reduced-motion-on"), false);
    assert.equal(logic.accepted({ok: false, error: "compositor is locked"}, "reduced-motion-on"), false);
    assert.equal(logic.accepted({ok: false, error: "process-exit"}, "reduced-motion-off"), false);
    assert.equal(logic.accepted(null, "reduced-motion-on"), false);
    assert.equal(logic.accepted("ok", "reduced-motion-on"), false);
});

test("a refused request is retried a bounded number of times", () => {
    assert.deepEqual(plain(logic.retryDelaysMs), [2000, 10000, 30000]);
    assert.equal(logic.retryDelay(logic.retryDelaysMs, 1), 2000);
    assert.equal(logic.retryDelay(logic.retryDelaysMs, 3), 30000);
    assert.equal(logic.retryDelay(logic.retryDelaysMs, 4), 0);
    assert.equal(logic.retryDelay(logic.retryDelaysMs, 0), 0);
    assert.equal(logic.retryDelay([], 1), 0);
    assert.equal(logic.retryDelay(null, 1), 0);
    assert.equal(logic.retryDelay(undefined, 1), 0);
    assert.equal(logic.retryDelay("2000", 1), 0);
    assert.equal(logic.retryDelay({length: 1.5, 0: 20}, 1), 0);
    // A list handed over from QML is index and length, not always an Array.
    assert.equal(logic.retryDelay({length: 2, 0: 20, 1: 40}, 2), 40);
    assert.equal(logic.retryDelay({length: 2, 0: 20, 1: 40}, 3), 0);
    assert.equal(logic.retryDelay([0, -5, 1.5, "20"], 1), 0);
    assert.equal(logic.retryDelay([0, -5, 1.5, "20"], 2), 0);
    assert.equal(logic.retryDelay([0, -5, 1.5, "20"], 3), 0);
    assert.equal(logic.retryDelay([0, -5, 1.5, "20"], 4), 0);
});

test("the shell uses the names the compositor gives these actions", () => {
    // The compositor's own tests check that each of its names parses back.
    const names = fs.readFileSync(path.join(__dirname, "../compositor/src/wm/reduced_motion.rs"), "utf8");
    assert.ok(names.includes(`Self::On => "${logic.onAction}"`));
    assert.ok(names.includes(`Self::Off => "${logic.offAction}"`));
});
