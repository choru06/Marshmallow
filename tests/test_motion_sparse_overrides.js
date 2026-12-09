// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const motion = require("./qml_js_loader")("motion.js");
const plain = value => JSON.parse(JSON.stringify(value));

test("absent controls and choices have exactly their existing defaults", () => {
    assert.deepEqual(plain(motion.normalizeOverrides({})), {});
    const defaults = Object.fromEntries(Array.from(motion.controls, item => [item.key, item.defaultValue]));
    for (const item of motion.choices) defaults[item.key] = undefined;
    assert.deepEqual(plain(motion.normalizeOverrides(defaults)), {});
    assert.deepEqual(plain(motion.normalizeOverrides({speed: 3, motionStrength: 0.4, motionDistance: 20, ambientEnabled:false})), {ambientEnabled:false});
    for (const input of [null, undefined, [], false, "x"]) assert.deepEqual(plain(motion.normalizeOverrides(input)), {});
});
test("ordered lookup retains inherited and non-enumerable values and getter order", () => {
    const actual = Object.create({curveX1:0.2});
    Object.defineProperty(actual, "curveX2", {value:0.7});
    const ordered = {curveX2:0.7,curveX1:0.2};
    assert.equal(JSON.stringify(motion.normalizeOverrides(actual)), JSON.stringify(motion.normalizeOverrides(ordered)));
    const reads=[];
    const input = new Proxy({}, {get(target, key){reads.push(key);return undefined;}});
    motion.normalizeOverrides(input);
    const expected = Array.from(motion.controls, c=>c.key).filter(k=>!["speed","motionStrength","motionDistance"].includes(k))
        .concat(Array.from(motion.choices, c=>c.key), ["ambientEnabled"]);
    assert.deepEqual(reads,expected);
});
test("unknown-key maps do not cause schema enumeration", () => {
    const input = new Proxy({ambientEnabled:false},{ownKeys(){assert.fail("must not enumerate unknown input keys");}});
    assert.deepEqual(plain(motion.normalizeOverrides(input)), {ambientEnabled:false});
});
