// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const G = require("./qml_js_loader")("SegmentGeometry.js");

test("a segment intent belongs to the observed value, label, index and revision", () => {
    const original = ["dark", "밤"];
    const intent = G.choiceIntent(1, 1, original);
    for (const revision of [0, 1, 2])
        for (const index of [0, 1, 2])
            for (const data of [null, [], ["dark"], ["new", "밤"], ["dark", "새 이름"], ["dark", "밤"]])
                for (const presented of [false, true])
                    assert.equal(G.matchesChoice(intent, revision, index, data, presented),
                        revision === 1 && index === 1 && !!data && data[0] === "dark"
                        && data[1] === "밤" && presented);
    original[0] = "replacement";
    assert.equal(G.matchesChoice(intent, 1, 1, original, true), false);
    assert.equal(G.matchesChoice(intent, 2, 1, ["dark", "밤"], true), false);
    assert.equal(G.matchesChoice(null, 1, 1, ["dark", "밤"], true), false);
    for (const index of [-1, .5, NaN, Infinity])
        assert.equal(G.choiceIntent(1, index, original), null);
});
