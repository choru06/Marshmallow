// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const Arrival = require("./qml_js_loader")("ArtworkArrival.js");

test("the ready cover and placeholder share one bounded reveal phase", () => {
    let previous = Arrival.pose(true, 0, true);
    for (let i = 0; i <= 10000; ++i) {
        const t = i / 10000;
        const p = Arrival.pose(true, t, true);
        assert.equal(p.cover, t);
        assert.ok(p.placeholder >= 0 && p.placeholder <= 1);
        assert.ok(p.cover >= previous.cover && p.placeholder <= previous.placeholder);
        assert.ok(1 - (1 - p.cover) * (1 - p.placeholder) >= 23 / 27 - 1e-12);
        previous = p;
    }
    assert.equal(previous.cover, 1);
    assert.equal(previous.placeholder, 0);
});

test("missing artwork, disabled fade and malformed phase have safe endpoints", () => {
    for (const phase of [-1, 0, .2, 1, 2, NaN, Infinity, undefined]) {
        for (const allowed of [true, false]) {
            const missing = Arrival.pose(false, phase, allowed);
            assert.equal(missing.cover, 0);
            assert.equal(missing.placeholder, 1);
        }
        const immediate = Arrival.pose(true, phase, false);
        assert.equal(immediate.cover, 1);
        assert.equal(immediate.placeholder, 0);
    }
    assert.equal(Arrival.pose(true, -1, true).cover, 0);
    assert.equal(Arrival.pose(true, 2, true).cover, 1);
    assert.equal(Arrival.pose(true, NaN, true).cover, 1);
});
