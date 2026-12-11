// SPDX-License-Identifier: MIT
// Block grid resolver (docs/APP-LAYOUT-BLOCKS.ko.md §4–§6).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const L = require("./qml_js_loader")("../apps/native/qml/Marshmallow/Kit/BlockLayout.js");

const plain = value => JSON.parse(JSON.stringify(value));
const example = () => JSON.parse(fs.readFileSync(
    path.join(__dirname, "../docs/schemas/examples/calculator.layout.json"), "utf8"));
const size = (minW, minH, maxW, maxH, defaultW, defaultH) => ({minW, minH, maxW, maxH, defaultW, defaultH});

// Mirrors the calculator pilot blocks of the design document.
function calculator() {
    return {
        app: "calculator",
        version: 1,
        blocks: [
            {id: "header", role: "supporting", required: true,
                size: {any: size(4, 1, 12, 1, 12, 1), compact: size(4, 1, 4, 1, 4, 1)}},
            {id: "display", role: "primary", required: true,
                size: {any: size(3, 2, 12, 6, 7, 3), compact: size(4, 2, 4, 6, 4, 3)}},
            {id: "keypad", role: "supporting", required: true, variants: ["comfortable", "compact"],
                size: {any: size(3, 5, 8, 10, 7, 7), compact: size(4, 5, 4, 10, 4, 7)}},
            {id: "history", role: "supporting", autoClasses: ["expanded"],
                size: {any: size(3, 4, 6, 20, 5, 10), compact: size(4, 4, 4, 20, 4, 8)}}
        ],
        renamed: {}
    };
}
function doc(cls, cells, extra) {
    return Object.assign({kind: "marshmallow.app-layout", schema: 1, app: "calculator", contract: 1,
        layouts: {[cls]: {cells}}}, extra || {});
}
function overlaps(a, b) {
    return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}
function assertSound(result, contract, cls) {
    const columns = L.columnsFor(cls);
    const seen = new Set();
    for (const cell of result.cells) {
        const block = contract.blocks.find(b => b.id === cell.block);
        assert.ok(block, `unknown block ${cell.block}`);
        const s = block.size[cls] || block.size.any;
        for (const key of ["x", "y", "w", "h"]) assert.ok(Number.isInteger(cell[key]));
        assert.ok(cell.x >= 0 && cell.y >= 0 && cell.x + cell.w <= columns, JSON.stringify(cell));
        assert.ok(cell.w >= Math.min(s.minW, columns) && cell.w <= Math.min(s.maxW, columns));
        assert.ok(cell.h >= s.minH && cell.h <= s.maxH);
        if (block.singleton !== false) assert.ok(!seen.has(cell.block), `duplicate ${cell.block}`);
        seen.add(cell.block);
    }
    for (let i = 0; i < result.cells.length; ++i)
        for (let j = i + 1; j < result.cells.length; ++j)
            assert.ok(!overlaps(result.cells[i], result.cells[j]),
                `${JSON.stringify(result.cells[i])} overlaps ${JSON.stringify(result.cells[j])}`);
    for (const block of contract.blocks)
        if (block.required) assert.ok(seen.has(block.id), `missing required ${block.id}`);
    assert.deepEqual(plain(result.order), plain(result.cells.map(c => c.block)));
}

test("size classes follow the 600/1024 boundaries with hysteresis when shrinking", () => {
    assert.equal(L.sizeClassFor(0), "compact");
    assert.equal(L.sizeClassFor(599), "compact");
    assert.equal(L.sizeClassFor(600), "medium");
    assert.equal(L.sizeClassFor(1023), "medium");
    assert.equal(L.sizeClassFor(1024), "expanded");
    assert.equal(L.sizeClassFor(NaN), "compact");
    assert.equal(L.sizeClassFor(-5), "compact");
    // Growing switches at the boundary; shrinking keeps the larger class for 24 px.
    assert.equal(L.sizeClassFor(600, "compact"), "medium");
    assert.equal(L.sizeClassFor(590, "medium"), "medium");
    assert.equal(L.sizeClassFor(576, "medium"), "medium");
    assert.equal(L.sizeClassFor(575, "medium"), "compact");
    assert.equal(L.sizeClassFor(1010, "expanded"), "expanded");
    assert.equal(L.sizeClassFor(999, "expanded"), "medium");
    assert.equal(L.sizeClassFor(500, "expanded"), "compact");
    assert.equal(L.sizeClassFor(700, "bogus"), "medium");
    assert.deepEqual([L.columnsFor("compact"), L.columnsFor("medium"), L.columnsFor("expanded")], [4, 8, 12]);
    assert.equal(L.columnsFor("bogus"), 0);
});

test("the published example document is valid and resolves unchanged", () => {
    const d = example();
    assert.deepEqual(plain(L.validateDocument(d)), []);
    const contract = calculator();
    assert.deepEqual(plain(L.validateContract(contract)), []);
    for (const cls of ["compact", "medium", "expanded"]) {
        const result = L.resolve(d, contract, cls);
        assert.equal(result.source, "document");
        assert.deepEqual(plain(result.notices), []);
        assertSound(result, contract, cls);
        const expected = d.layouts[cls].cells.map(c => Object.assign({variant: null}, c));
        const sorted = expected.slice().sort((a, b) => a.y - b.y || a.x - b.x);
        assert.deepEqual(plain(result.cells).map(c => ({block: c.block, x: c.x, y: c.y, w: c.w, h: c.h})),
            sorted.map(c => ({block: c.block, x: c.x, y: c.y, w: c.w, h: c.h})));
    }
    assert.equal(L.resolve(d, contract, "expanded").cells.find(c => c.block === "keypad").variant, "comfortable");
    assert.equal(L.resolve(d, contract, "medium").cells.find(c => c.block === "keypad").variant, "comfortable");
});

test("document validation mirrors the schema and reports every problem", () => {
    const codes = d => plain(L.validateDocument(d)).map(e => e.code);
    const base = example();
    const mutate = f => { const d = example(); f(d); return codes(d); };
    assert.deepEqual(codes(null), ["notObject"]);
    assert.deepEqual(codes([]), ["notObject"]);
    assert.ok(mutate(d => { d.kind = "other"; }).includes("kind"));
    assert.ok(mutate(d => { d.schema = 2; }).includes("newerSchema"));
    assert.ok(mutate(d => { d.schema = 0; }).includes("schema"));
    assert.ok(mutate(d => { d.app = "Calc"; }).includes("app"));
    assert.ok(mutate(d => { d.contract = 1.5; }).includes("contract"));
    assert.ok(mutate(d => { d.contract = 1000; }).includes("contract"));
    assert.ok(mutate(d => { d.name = ""; }).includes("name"));
    assert.ok(mutate(d => { d.name = "가".repeat(41); }).includes("name"));
    assert.deepEqual(mutate(d => { d.name = "가".repeat(40); }), []);
    // 40 code points, 80 UTF-16 units: still valid like JSON Schema maxLength.
    assert.deepEqual(mutate(d => { d.name = "🍡".repeat(40); }), []);
    assert.ok(mutate(d => { d.owner = "me"; }).includes("unknownKey"));
    assert.ok(mutate(d => { d.layouts = {}; }).includes("layouts"));
    assert.ok(mutate(d => { d.layouts.huge = {cells: []}; }).includes("unknownKey"));
    assert.ok(mutate(d => { d.layouts.compact = {cells: [], extra: 1}; }).includes("unknownKey"));
    assert.ok(mutate(d => { d.layouts.compact = {}; }).includes("cells"));
    assert.ok(mutate(d => { d.layouts.compact.cells = Array(33).fill({block: "a", x: 0, y: 0, w: 1, h: 1}); })
        .includes("cells"));
    assert.ok(mutate(d => { d.layouts.compact.cells[0].x = 4; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.compact.cells[0].w = 5; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].x = 11; }).length === 0);
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].y = 64; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].h = 0; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].h = 65; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].w = 1.5; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].x = "0"; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].block = "Bad ID"; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].variant = ""; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0].note = "x"; }).includes("cell"));
    assert.ok(mutate(d => { d.layouts.expanded.cells[0] = null; }).includes("cell"));
    // Inherited keys are not part of a document.
    const inherited = Object.create({owner: "me"});
    Object.assign(inherited, base);
    assert.deepEqual(codes(inherited), []);
    // The validator never mutates its input.
    const frozen = example();
    const before = JSON.stringify(frozen);
    L.validateDocument(frozen);
    assert.equal(JSON.stringify(frozen), before);
});

test("contract validation rejects ambiguous or impossible contracts", () => {
    const codes = c => plain(L.validateContract(c)).map(e => e.code);
    assert.deepEqual(codes(null), ["notObject"]);
    const mutate = f => { const c = calculator(); f(c); return codes(c); };
    assert.ok(mutate(c => { c.app = "Calc"; }).includes("app"));
    assert.ok(mutate(c => { c.version = 0; }).includes("version"));
    assert.ok(mutate(c => { c.blocks = []; }).includes("blocks"));
    assert.ok(mutate(c => { c.blocks[1].id = "header"; }).includes("duplicateBlock"));
    assert.ok(mutate(c => { c.blocks[0].role = "primary"; }).includes("primary"));
    assert.ok(mutate(c => { c.blocks[1].role = "supporting"; }).includes("primary"));
    assert.ok(mutate(c => { c.blocks[2].size.any.minW = 9; }).includes("size"));
    assert.ok(mutate(c => { c.blocks[2].size.any.defaultH = 11; }).includes("size"));
    assert.ok(mutate(c => { delete c.blocks[2].size; }).includes("size"));
    assert.ok(mutate(c => { c.blocks[2].size.compact.minW = 5; }).includes("size"));
    assert.ok(mutate(c => { c.blocks[2].variants = []; }).includes("variants"));
    assert.ok(mutate(c => { c.blocks[3].autoClasses = ["huge"]; }).includes("autoClasses"));
    assert.ok(mutate(c => { c.renamed = {old: "missing"}; }).includes("renamed"));
    assert.deepEqual(mutate(c => { c.renamed = {log: "history"}; }), []);
});

test("unknown, duplicate and renamed blocks are handled per cell", () => {
    const contract = calculator();
    contract.version = 2;
    contract.renamed = {log: "history"};
    const result = L.resolve(doc("expanded", [
        {block: "header", x: 0, y: 0, w: 12, h: 1},
        {block: "display", x: 0, y: 1, w: 7, h: 3},
        {block: "keypad", x: 0, y: 4, w: 7, h: 7, variant: "sparkly"},
        {block: "log", x: 7, y: 1, w: 5, h: 10},
        {block: "weather", x: 7, y: 11, w: 3, h: 3},
        {block: "display", x: 0, y: 11, w: 4, h: 3}
    ]), contract, "expanded");
    assertSound(result, contract, "expanded");
    assert.ok(result.cells.some(c => c.block === "history"));
    assert.equal(result.cells.find(c => c.block === "keypad").variant, "comfortable");
    assert.deepEqual(plain(result.notices).map(n => [n.code, n.block]), [
        ["unknownVariant", "keypad"], ["unknownBlock", "weather"], ["duplicateBlock", "display"]]);
    // Renames only apply to documents written for an older contract.
    const current = L.resolve(doc("expanded", [{block: "log", x: 0, y: 0, w: 5, h: 5}], {contract: 2}),
        contract, "expanded");
    assert.ok(plain(current.notices).some(n => n.code === "unknownBlock" && n.block === "log"));
    // A rename onto a block already present counts as a duplicate, not a second copy.
    const both = L.resolve(doc("expanded", [
        {block: "history", x: 7, y: 1, w: 5, h: 10}, {block: "log", x: 0, y: 12, w: 5, h: 10}]),
    contract, "expanded");
    assert.equal(both.cells.filter(c => c.block === "history").length, 1);
});

test("non-singleton blocks may repeat", () => {
    const contract = calculator();
    contract.blocks.push({id: "clock", role: "supporting", singleton: false, autoClasses: [],
        size: {any: size(2, 2, 4, 4, 2, 2)}});
    const result = L.resolve(doc("expanded", [
        {block: "clock", x: 0, y: 0, w: 2, h: 2}, {block: "clock", x: 2, y: 0, w: 2, h: 2}]),
    contract, "expanded");
    assert.equal(result.cells.filter(c => c.block === "clock").length, 2);
    assertSound(result, contract, "expanded");
});

test("cells are clamped to the block limits and the grid", () => {
    const contract = calculator();
    const result = L.resolve(doc("expanded", [
        {block: "header", x: 0, y: 0, w: 12, h: 1},
        {block: "display", x: 10, y: 1, w: 12, h: 30},
        {block: "keypad", x: 11, y: 20, w: 1, h: 1}
    ]), contract, "expanded");
    assertSound(result, contract, "expanded");
    const display = result.cells.find(c => c.block === "display");
    assert.deepEqual([display.x, display.w, display.h], [0, 12, 6]);
    const keypad = result.cells.find(c => c.block === "keypad");
    // x moves left first to keep the requested column span on the grid.
    assert.deepEqual([keypad.x, keypad.w, keypad.h], [9, 3, 5]);
    assert.deepEqual(plain(result.notices).map(n => [n.code, n.block]),
        [["resized", "display"], ["resized", "keypad"]]);
});

test("overlaps push later cells down without dropping or shrinking them", () => {
    const contract = calculator();
    const cells = [
        {block: "header", x: 0, y: 0, w: 12, h: 1},
        {block: "display", x: 0, y: 1, w: 7, h: 3},
        {block: "keypad", x: 0, y: 2, w: 7, h: 7},
        {block: "history", x: 7, y: 0, w: 5, h: 10}
    ];
    const result = L.resolve(doc("expanded", cells), contract, "expanded");
    assertSound(result, contract, "expanded");
    const at = id => result.cells.find(c => c.block === id);
    // Placement runs in (y, x) order: header, history, display, keypad.
    // history meets the full-width header and drops one row; keypad drops below display.
    assert.deepEqual([at("display").y, at("keypad").y, at("keypad").h, at("history").y], [1, 4, 7, 1]);
    assert.deepEqual(plain(result.notices).filter(n => n.code === "moved").map(n => n.block).sort(),
        ["history", "keypad"]);
    // Earlier document position wins ties at the same (y, x).
    const tie = L.resolve(doc("expanded", [
        {block: "keypad", x: 0, y: 0, w: 7, h: 7},
        {block: "display", x: 0, y: 0, w: 7, h: 3}]), contract, "expanded");
    assert.deepEqual(plain(tie.cells.slice(0, 2).map(c => [c.block, c.y])), [["keypad", 0], ["display", 7]]);
});

test("missing required blocks are appended below and the primary block fills its row", () => {
    const contract = calculator();
    const result = L.resolve(doc("expanded", [
        {block: "history", x: 7, y: 0, w: 5, h: 10},
        {block: "display", x: 0, y: 0, w: 4, h: 3}
    ]), contract, "expanded");
    assertSound(result, contract, "expanded");
    const at = id => result.cells.find(c => c.block === id);
    // display grows right up to history (columns 0..6).
    assert.deepEqual([at("display").x, at("display").w], [0, 7]);
    assert.deepEqual(plain(result.notices).filter(n => n.code === "requiredAdded").map(n => n.block),
        ["header", "keypad"]);
    assert.equal(at("header").y, 10);
    assert.equal(at("keypad").y, 11);
    // The primary block never grows beyond its maximum width.
    const narrow = calculator();
    narrow.blocks[1].size.any.maxW = 5;
    narrow.blocks[1].size.any.defaultW = 5;
    const capped = L.resolve(doc("expanded", [{block: "display", x: 3, y: 0, w: 3, h: 3}]), narrow, "expanded");
    const display = capped.cells.find(c => c.block === "display");
    assert.equal(display.w, 5);
    assertSound(capped, narrow, "expanded");
});

test("a missing size class is scaled from the next larger one", () => {
    const contract = calculator();
    const d = example();
    delete d.layouts.medium;
    const result = L.resolve(d, contract, "medium");
    assert.equal(result.source, "scaled");
    assertSound(result, contract, "medium");
    // header 12 → 8 columns; display 7 → 5 (rounded) then grows to the free row space.
    assert.deepEqual(plain(result.cells.slice(0, 1).map(c => [c.block, c.x, c.w])), [["header", 0, 8]]);
    delete d.layouts.expanded;
    const compact = L.resolve(d, contract, "compact");
    assert.equal(compact.source, "document");
    const fromMedium = L.resolve({...example(), layouts: {medium: example().layouts.medium}}, contract, "compact");
    assert.equal(fromMedium.source, "scaled");
    assertSound(fromMedium, contract, "compact");
});

test("without any usable layout the contract order is auto-flowed", () => {
    const contract = calculator();
    for (const input of [undefined, null, {}, doc("compact", []), {...example(), app: "music"}, {...example(), schema: 2}]) {
        for (const cls of ["compact", "medium", "expanded"]) {
            const result = L.resolve(input, contract, cls);
            assertSound(result, contract, cls);
            if (input && input.layouts && input.layouts.compact && cls !== "compact") {
                assert.equal(result.source, "auto");
            }
        }
    }
    const expanded = L.resolve(null, contract, "expanded");
    assert.equal(expanded.source, "auto");
    assert.deepEqual(plain(expanded.order), ["header", "display", "history", "keypad"]);
    // history is auto-placed only where autoClasses allows it.
    assert.ok(!L.resolve(null, contract, "compact").order.includes("history"));
    assert.deepEqual(plain(L.resolve({...example(), app: "music"}, contract, "compact").notices).map(n => n.code),
        ["wrongApp"]);
    assert.deepEqual(plain(L.resolve({...example(), schema: 2}, contract, "compact").notices).map(n => n.code),
        ["newerSchema"]);
    assert.deepEqual(plain(L.resolve({kind: "x"}, contract, "compact").notices).map(n => n.code),
        ["invalidDocument"]);
    // An empty but valid layout still yields every required block.
    const empty = L.resolve(doc("compact", []), contract, "compact");
    assert.equal(empty.source, "document");
    assert.deepEqual(plain(empty.order), ["header", "display", "keypad"]);
});

test("an invalid size class or contract is reported instead of guessed", () => {
    assert.throws(() => L.resolve(example(), calculator(), "huge"), /size class/);
    const broken = calculator();
    broken.blocks[1].role = "supporting";
    assert.throws(() => L.resolve(example(), broken, "compact"), /contract/);
});

test("resolution is deterministic, pure and order follows reading order", () => {
    const contract = calculator();
    const d = example();
    const before = JSON.stringify(d);
    const contractBefore = JSON.stringify(contract);
    const a = L.resolve(d, contract, "expanded");
    const b = L.resolve(d, contract, "expanded");
    assert.deepEqual(plain(a), plain(b));
    assert.equal(JSON.stringify(d), before);
    assert.equal(JSON.stringify(contract), contractBefore);
    assert.deepEqual(plain(a.order), ["header", "display", "history", "keypad"]);
    // Returned cells are copies: editing them does not leak into the next call.
    a.cells[0].x = 99;
    assert.equal(L.resolve(d, contract, "expanded").cells[0].x, 0);
});

test("random documents always resolve to a sound layout", () => {
    let seed = 0x5eed;
    const rand = n => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed % n; };
    const ids = ["header", "display", "keypad", "history", "weather", "log"];
    const contract = calculator();
    for (let round = 0; round < 400; ++round) {
        const cls = ["compact", "medium", "expanded"][rand(3)];
        const columns = L.columnsFor(cls);
        const cells = [];
        for (let i = rand(9); i > 0; --i)
            cells.push({block: ids[rand(ids.length)], x: rand(columns), y: rand(30),
                w: 1 + rand(columns), h: 1 + rand(20)});
        const d = doc(cls, cells);
        assert.deepEqual(plain(L.validateDocument(d)), [], JSON.stringify(d));
        assertSound(L.resolve(d, contract, cls), contract, cls);
    }
});
