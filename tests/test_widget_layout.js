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
    assert.deepEqual(Array.from(result.shown), ids);
    assert.deepEqual(Array.from(result.omitted), []);
    assert.equal(result.columns, 3);
    assertWhole(result, heights, limit);
    // Reading order: column by column, top to bottom.
    const order = result.shown.slice().sort((a, b) => result.positions[a].column - result.positions[b].column
        || result.positions[a].y - result.positions[b].y);
    assert.deepEqual(Array.from(order), ids);
});
test("the fewest columns are used when there is room", () => {
    const result = layout.fit(ids, heights, 2100 - 152 - 32, layout.maxColumns(2560 - 48, 368, 12), 12);
    assert.equal(result.columns, 1);
    assert.deepEqual(Array.from(result.omitted), []);
});
test("cards that do not fit are left out from the end of the order, never cut", () => {
    const limit = 400;
    const result = layout.fit(ids, heights, limit, 2, 12);
    assertWhole(result, heights, limit);
    assert.ok(result.omitted.length > 0);
    // The shown cards are a prefix of the order, apart from cards taller than the area.
    const fitting = ids.filter(id => heights[id] <= limit);
    assert.deepEqual(Array.from(result.shown), fitting.slice(0, result.shown.length));
    assert.deepEqual(Array.from(result.omitted), ids.filter(id => !result.shown.includes(id)));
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
                assert.deepEqual(Array.from(result.shown.concat(result.omitted).sort()), chosen.slice().sort());
            }
        }
    }
});
test("an empty board and a single narrow area stay valid", () => {
    assert.deepEqual(Array.from(layout.fit([], heights, 100, 1, 12).shown), []);
    assert.equal(layout.maxColumns(200, 368, 12), 1);
    assert.equal(layout.maxColumns(0, 368, 12), 1);
});

test("overflowing board reads each height once and keeps the same fitting prefix", () => {
    const keys = Array.from({length: 256}, (_, i) => "card" + i);
    let reads = 0;
    const sizes = Object.fromEntries(keys.map((id,i) => [id, i % 9 === 0 ? 120 : 20]));
    const measured = {};
    for (const id of keys) Object.defineProperty(measured,id,{get(){reads++;return sizes[id];}});
    const result = layout.fit(keys, measured, 100, 2, 4);
    const eligible = keys.filter(id => sizes[id] <= 100);
    assert.deepEqual(Array.from(result.shown), eligible.slice(0,8));
    assert.deepEqual(Array.from(result.omitted), keys.filter(id => !result.shown.includes(id)));
    assert.equal(result.columns,2);
    assert.equal(result.height,92);
    assert.equal(reads,keys.length);
});

test("first-card settings height is planned before selection and remains inside the area", () => {
    for (let limit = 1; limit <= 180; limit++) for (let columns = 1; columns <= 3; columns++) {
        const keys = ["a", "b", "c", "d"];
        const base = {a: 60, b: 40, c: 70, d: 20};
        const first = {a: 90, b: 70, c: 100, d: 50};
        const plan = layout.fit(keys, base, limit, columns, 8, first);
        const owner = keys.find(id => first[id] <= limit);
        assert.equal(plan.shown[0], owner);
        const sizes = Object.assign({}, base, owner ? {[owner]: first[owner]} : {});
        assertWhole(plan, sizes, limit);
        for (const id of plan.shown) assert.equal(plan.heights[id], sizes[id]);
        assert.equal(plan.height, Math.max(0, ...plan.shown.map(id => plan.positions[id].y + sizes[id])));
        // Repeating the plan cannot change the owner based on its last visibility.
        assert.equal(JSON.stringify(plan), JSON.stringify(layout.fit(keys, base, limit, columns, 8, first)));
    }
});
test("independent geometry tokens preserve bounds and priority in every combination", () => {
    for (const w of [0,240,320,390,800,1200,1920]) for (const h of [0,250,600,1500])
        for (const compact of [false,true]) for (const width of ["narrow","standard","wide"])
            for (const spacing of ["tight","normal","airy"]) for (const cap of [0,1,2,3]) {
                const g = layout.columnGeometry(w,compact,width,spacing,cap);
                const result = layout.fit(ids,heights,w > 0 ? h : 0,g.columns,g.gap);
                assertWhole(result,heights,h);
                assert.ok(!cap || result.columns <= cap);
                if (result.shown.length) assert.ok(result.columns*g.width+(result.columns-1)*g.gap <= w);
                for (const right of [false,true]) for (const bottom of [false,true]) {
                    const pos = layout.physicalPositions(result,g.width,g.gap,right,bottom);
                    for (const id of result.shown) {
                        assert.ok(pos[id].x >= 0 && pos[id].x+g.width <= w);
                        assert.ok(pos[id].y >= 0 && pos[id].y+heights[id] <= h);
                        if (id === result.shown[0])
                            assert.equal(pos[id].x,right ? (result.columns-1)*(g.width+g.gap) : 0);
                    }
                }
            }
    assert.deepEqual(JSON.parse(JSON.stringify(layout.columnGeometry(1000,false,"standard","normal",0))),
        {width:368,gap:12,columns:2});
    assert.deepEqual(JSON.parse(JSON.stringify(layout.columnGeometry(1000,true,"standard","normal",0))),
        {width:300,gap:12,columns:3});
});
test("missing measurements are omitted until positive and finite", () => {
    const result = layout.fit(["a","b","c","d","e"],{a:0,b:NaN,c:-5,d:Infinity,e:60},100,1,12);
    assert.deepEqual(Array.from(result.shown),["e"]);
    assert.deepEqual(Array.from(result.omitted),["a","b","c","d"]);
});
test("per-output reports contain actual anchored rectangles and no content", () => {
    for (const w of [0,320,800,1600,2560]) for (const h of [0,250,600,1000])
        for (const right of [false,true]) for (const bottom of [false,true]) for (const edge of [false,true]) {
            const g = layout.columnGeometry(w,false,"wide","airy",3);
            const result = layout.fit(ids,heights,w > 0 ? h : 0,g.columns,g.gap);
            const local = layout.physicalPositions(result,g.width,g.gap,right && edge,bottom);
            const report = layout.screenReport(result,local,g.width,g.gap,w,h,right,bottom,false,false);
            assert.deepEqual(Array.from(report.cards.map(c=>c.id)),Array.from(result.shown));
            assert.deepEqual(Array.from(report.omitted),Array.from(result.omitted));
            assert.deepEqual(Object.keys(report).sort(),["autoCompact","cards","columns","compact","height","omitted","width"]);
            for(const card of report.cards) {
                assert.deepEqual(Object.keys(card).sort(),["height","id","width","x","y"]);
                assert.ok(card.x >= 0 && card.x+card.width <= w);
                assert.ok(card.y >= 0 && card.y+card.height <= h);
            }
            if(report.cards.length) {
                assert.equal(Math.min(...report.cards.map(c=>c.x)),right ? w-result.columns*g.width-(result.columns-1)*g.gap : 0);
                assert.equal(Math.min(...report.cards.map(c=>c.y)),bottom ? h-result.height : 0);
            } else assert.equal(report.columns,0);
        }
});
test("density measurement key ignores order and subpixel noise but detects content geometry",()=>{
    const keys=["clock","memo"];
    const first={clock:80,memo:100};
    const key=layout.measurementKey(keys,{clock:60,memo:90},first);
    assert.equal(key,layout.measurementKey(keys.slice().reverse(),{memo:90.04,clock:60.02},first));
    assert.notEqual(key,layout.measurementKey(keys,{clock:60,memo:120},first));
    assert.notEqual(key,layout.measurementKey(keys,{clock:60,memo:90},{...first,memo:120}));
    assert.notEqual(key,layout.measurementKey(["clock"],{clock:60,memo:90},first));
    assert.notEqual(key,layout.measurementKey(keys,{clock:60},first));
});
console.log(`${count} widget layout tests passed`);
