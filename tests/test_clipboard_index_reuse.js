// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/SessionExtrasLogic.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
function context() {
    const ctx = vm.createContext({});
    vm.runInContext(source + `
        var normalizations = 0;
        const originalSearchText = searchText;
        searchText = function(value) { ++normalizations; return originalSearchText(value); };
    `, ctx);
    return ctx;
}
const plain = value => JSON.parse(JSON.stringify(value));

test("one new clipboard record normalizes only that value", () => {
    const logic = context();
    const history = {pinned: ["ＦＯＯ"], recent: Array.from({length: 39}, (_, i) => "한글 " + i)};
    const previous = logic.indexHistory(history);
    assert.equal(logic.normalizations, 40);
    const next = {...history, recent: logic.addText(history.recent, "new record", history.pinned)};
    logic.normalizations = 0;
    const indexed = logic.indexHistory(next, previous);
    assert.equal(logic.normalizations, 1);
    assert.equal(indexed.pinned[0], previous.pinned[0]);
    assert.equal(indexed.recent[1], previous.recent[0]);
    assert.deepEqual(plain(indexed), plain(logic.indexHistory(next)));
    assert.equal(indexed.recent.some(entry => entry.value === history.recent[38]), false);
});

test("pin, reorder and removal reuse only live exact values", () => {
    const logic = context();
    const history = {pinned: ["Ａ"], recent: ["A", "Cafe\u0301", "Café", "other"]};
    const initial = logic.indexHistory(history);
    const pinned = logic.togglePin(history, "A");
    logic.normalizations = 0;
    const index = logic.indexHistory(pinned, initial);
    assert.equal(logic.normalizations, 0);
    assert.equal(index.pinned[1], initial.recent[0]);
    const reordered = {...pinned, recent: logic.addText(pinned.recent, "other", pinned.pinned)};
    const second = logic.indexHistory(reordered, index);
    assert.equal(logic.normalizations, 0);
    assert.equal(second.recent[0], initial.recent[3]);
    const removed = {...reordered, recent: reordered.recent.filter(value => value !== "Cafe\u0301")};
    const third = logic.indexHistory(removed, second);
    assert.equal(logic.normalizations, 0);
    assert.equal(third.recent.some(entry => entry.value === "Cafe\u0301"), false);
    const restored = {...removed, recent: logic.addText(removed.recent, "Cafe\u0301", removed.pinned)};
    const fourth = logic.indexHistory(restored, third);
    assert.equal(logic.normalizations, 1, "a deleted value cannot be reused from an older snapshot");
    for (const literal of [false, true]) for (const pinnedOnly of [false, true]) for (const query of ["", "a", "Ａ", "Cafe\u0301", "Café", "other"]) {
        assert.deepEqual(plain(logic.filterIndexedHistory(fourth, query, pinnedOnly, literal)),
            plain(logic.filterHistory(restored, query, pinnedOnly, literal)));
    }
    const cleared = logic.indexHistory(logic.clearRecorded(restored, restored, false), fourth);
    assert.deepEqual(plain(cleared), {pinned: [], recent: []});
    logic.normalizations = 0;
    logic.indexHistory(restored, null);
    assert.equal(logic.normalizations, restored.pinned.length + restored.recent.length);
});

test("each search owns its index and null retires all reusable entries", () => {
    const logic = context();
    const history = {pinned: ["ＦＯＯ"], recent: ["foo", "한글"]};
    const first = logic.createHistoryIndexer();
    const second = logic.createHistoryIndexer();
    const initial = first(history);
    logic.normalizations = 0;
    assert.equal(first(history).recent[0], initial.recent[0]);
    assert.equal(logic.normalizations, 0);
    assert.notEqual(second(history).recent[0], initial.recent[0]);
    assert.equal(logic.normalizations, 3);
    assert.equal(first(null), null);
    logic.normalizations = 0;
    assert.notEqual(first(history).recent[0], initial.recent[0]);
    assert.equal(logic.normalizations, 3);
});
