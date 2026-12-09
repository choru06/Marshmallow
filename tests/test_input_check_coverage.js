// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("./qml_js_loader")("InputCheckLogic.js");
test("coverage follows the selected group while retaining the full session", () => {
    let state = L.fresh();
    const groups = ["basic","letters","numbers","functions"];
    for (const group of groups) {
        for (const id of L.keyTargets(group)) {
            state = L.keyUp(L.keyDown(state,id,false,group),id,false);
            for (const other of groups) {
                const targets = L.keyTargets(other);
                const expected = targets.filter(k => state.seen.includes(k)).length / targets.length;
                assert.equal(L.coverage(state,other).keys,expected);
            }
        }
    }
    assert.equal(state.seen.length,73);
    for (const group of groups) assert.equal(L.coverage(state,group).keys,1);
    assert.equal(L.coverage(state,"unknown").keys,0);
    assert.equal(L.coverage(state).keys,1);
    assert.equal(L.coverage(state).pointer,0);
    for (const id of L.pointer) state = L.observePointer(state,id);
    assert.equal(L.coverage(state,"letters").pointer,1);
});
