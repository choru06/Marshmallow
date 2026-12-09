const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../qml/Fonts.qml"), "utf8");
const begin = source.indexOf("    function stepResult(");
assert.ok(begin >= 0);
const end = source.indexOf("    function clearFilters()", begin);
const implementation = source.slice(begin, end);
function setup({rows = ["A", "B", "C"], familyA = "A", familyB = "C",
                compare = false, target = "A", composing = false, pending = null} = {}) {
    const state = {
        rows: rows.map(family => ({family})), familyA, familyB, compare, target,
        search: {inputMethodComposing: composing}, delay: {running: pending !== null},
        list: {positionViewAtIndex(index, mode) { state.positions.push([index, mode]); }},
        ListView: {Contain: 7}, positions: [], refreshed: 0, selections: [],
        refresh() { state.refreshed++; state.rows = pending.map(family => ({family})); state.delay.running = false; },
        selectFamily(name) {
            state.selections.push(name);
            if (state.target === "B" && state.compare) state.familyB = name;
            else state.familyA = name;
        }
    };
    state.step = new Function("state", "with (state) {" + implementation + "; return stepResult; }")(state);
    return state;
}
test("navigation respects boundaries and current comparison target", () => {
    for (const compare of [false, true]) for (const target of ["A", "B"])
        for (const selected of ["A", "B", "C", "outside"])
            for (const direction of [-1, 1]) {
                const s = setup({compare, target, familyA: selected, familyB: selected});
                const i = ["A", "B", "C"].indexOf(selected);
                const expected = i < 0 ? (direction > 0 ? 0 : 2) : Math.max(0, Math.min(2, i + direction));
                assert.equal(s.step(direction), true);
                assert.deepEqual(s.positions, [[expected, 7]]);
                const active = compare && target === "B" ? "familyB" : "familyA";
                assert.equal(s[active], ["A", "B", "C"][expected]);
                assert.equal(s[active === "familyA" ? "familyB" : "familyA"], selected);
            }
});
test("pending searches commit before selecting and never use removed results", () => {
    const s = setup({pending: ["D", "E"]});
    assert.equal(s.step(1), true);
    assert.equal(s.refreshed, 1);
    assert.equal(s.familyA, "D");
    assert.equal(s.step(1), true);
    assert.equal(s.familyA, "E");
    assert.equal(s.refreshed, 1);
    const empty = setup({pending: []});
    assert.equal(empty.step(-1), false);
    assert.equal(empty.refreshed, 1);
    assert.deepEqual(empty.selections, []);
    assert.deepEqual(empty.positions, []);
});
test("IME, invalid direction and empty catalog do not change selection", () => {
    for (const direction of [-1, 1, 0, 2, NaN]) {
        const s = setup({composing: true, pending: ["D"]});
        assert.equal(s.step(direction), false);
        assert.equal(s.refreshed, 0);
        assert.deepEqual(s.selections, []);
    }
    for (const direction of [0, 2, NaN]) {
        const s = setup({pending: ["D"]});
        assert.equal(s.step(direction), false);
        assert.equal(s.refreshed, 0);
    }
    const s = setup({rows: []});
    assert.equal(s.step(1), false);
    assert.deepEqual(s.positions, []);
});
