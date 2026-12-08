// SPDX-License-Identifier: MIT
// Desktop widget placement: every card whole, in order, inside the given area.
const assert = require("node:assert/strict");
const load = require("./qml_js_loader.js");
const layout = load("WidgetLayout.js");
let count = 0;
function test(name, run) { run(); count++; console.log("PASS " + name); }

const ids = ["clock", "timer", "memo", "media", "calendar", "tasks", "weather", "system", "shortcuts", "dday", "habit"];
// Representative comfortable heights.
const heights = {clock: 162, timer: 112, memo: 202, media: 72, calendar: 422, tasks: 131, weather: 131,
    system: 107, shortcuts: 104, dday: 106, habit: 152};

function assertWhole(result, heights, limit) {
    for (const id of result.shown) {
        const place = result.positions[id];
        assert.ok(place.y >= 0 && place.y + heights[id] <= limit, `${id} is cut at ${place.y}+${heights[id]} > ${limit}`);
        assert.ok(place.column < result.columns);
    }
    // Cards in one column never overlap.
    for (const a of result.shown) for (const b of result.shown) {
        if (a === b || result.positions[a].column !== result.positions[b].column) continue;
        const [pa, pb] = [result.positions[a], result.positions[b]];
        assert.ok(pa.y + heights[a] <= pb.y || pb.y + heights[b] <= pa.y, `${a} overlaps ${b}`);
    }
}

test("all eleven cards flow into three columns at 1920x900 and keep their order", () => {
    const limit = 900 - 64 - 88 - 32;
    const result = layout.fit(ids, heights, limit, layout.maxColumns(1920 - 16 - 32, 368, 12), 12);
    assert.deepEqual(result.shown, ids);
    assert.deepEqual(result.omitted, []);
    assert.equal(result.columns, 3);
    assertWhole(result, heights, limit);
    // Reading order: column by column, top to bottom.
    const order = result.shown.slice().sort((a, b) => result.positions[a].column - result.positions[b].column
        || result.positions[a].y - result.positions[b].y);
    assert.deepEqual(order, ids);
});
test("the fewest columns are used when there is room", () => {
    const result = layout.fit(ids, heights, 2100 - 152 - 32, layout.maxColumns(2560 - 48, 368, 12), 12);
    assert.equal(result.columns, 1);
    assert.deepEqual(result.omitted, []);
});
test("cards that do not fit are left out from the end of the order, never cut", () => {
    const limit = 400;
    const result = layout.fit(ids, heights, limit, 2, 12);
    assertWhole(result, heights, limit);
    assert.ok(result.omitted.length > 0);
    // The shown cards are a prefix of the order, apart from cards taller than the area.
    const fitting = ids.filter(id => heights[id] <= limit);
    assert.deepEqual(result.shown, fitting.slice(0, result.shown.length));
    assert.deepEqual(result.omitted, ids.filter(id => !result.shown.includes(id)));
    assert.ok(result.omitted.includes("calendar"), "a card taller than the area is left out");
});
test("every combination fits at the four reference sizes without a clipped card", () => {
    const sizes = [[1280, 800], [1920, 1200], [2560, 1600], [800, 1280]];
    for (const [w, h] of sizes) {
        const limit = h - 152 - 32;
        for (let mask = 1; mask < 1 << ids.length; mask++) {
            const chosen = ids.filter((_, i) => mask & (1 << i));
            for (const column of [368, 300]) {
                const result = layout.fit(chosen, heights, limit, layout.maxColumns(w - 48, column, 12), 12);
                assertWhole(result, heights, limit);
                assert.ok(result.columns * column + (result.columns - 1) * 12 <= w - 48);
                assert.deepEqual(result.shown.concat(result.omitted).sort(), chosen.slice().sort());
            }
        }
    }
});
test("an empty board and a single narrow area stay valid", () => {
    assert.deepEqual(layout.fit([], heights, 100, 1, 12).shown, []);
    assert.equal(layout.maxColumns(200, 368, 12), 1);
    assert.equal(layout.maxColumns(0, 368, 12), 1);
});
test("capacity failure stops packing without rescanning the tail", () => {
    const ordered = Array.from({length: 1000}, (_, i) => "card" + i);
    let reads = 0;
    const measured = new Proxy({}, {get() { ++reads; return 20; }});
    const result = layout.fit(ordered, measured, 40, 1, 0);
    assert.deepEqual(result.shown, ordered.slice(0, 2));
    assert.deepEqual(result.omitted, ordered.slice(2));
    assert.equal(result.height, 40);
    assert.equal(reads, 3);
});
test("oversized cards before and after the fitted prefix preserve omission order", () => {
    const result = layout.fit(["large", "a", "b", "c", "huge", "d"],
        {large: 100, a: 20, b: 20, c: 20, huge: 90, d: 1}, 40, 1, 0);
    assert.deepEqual(result.shown, ["a", "b"]);
    assert.deepEqual(result.omitted, ["large", "c", "huge", "d"]);
    assert.deepEqual(JSON.parse(JSON.stringify(result.positions)), {a: {column: 0, y: 0}, b: {column: 0, y: 20}});
});
console.log(`${count} widget layout tests passed`);
