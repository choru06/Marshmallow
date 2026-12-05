const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/SessionExtrasLogic.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
const logic = vm.runInNewContext(source + "\n({addText, togglePin, historyLimit, pinLimit, validPower, validPalette, paletteOptions})");
test("clipboard history is bounded, deduplicated and ignores invalid inputs", () => {
    let history = [];
    for (let i = 0; i < 60; i++) history = logic.addText(history, "item " + i);
    assert.equal(history.length, 40);
    history = logic.addText(history, "item 35");
    assert.equal(history[0], "item 35");
    assert.equal(history.filter(s => s === "item 35").length, 1);
    for (const invalid of ["", " ", "a".repeat(32769), "a\0b", 5]) assert.equal(logic.addText(history, invalid), history);
});
test("pinned clipboard entries are protected within the total cap", () => {
    let history = {pinned: [], recent: []};
    for (let i = 0; i < logic.historyLimit; i++)
        history.recent = logic.addText(history.recent, "item " + i);
    for (let i = 0; i < logic.pinLimit; i++)
        history = logic.togglePin(history, "item " + i);
    assert.equal(history.pinned.length, logic.pinLimit);
    assert.equal(logic.togglePin(history, "item " + logic.pinLimit), history);
    assert.equal(logic.togglePin(history, "missing"), history);
    for (let i = logic.historyLimit; i < 100; i++)
        history.recent = logic.addText(history.recent, "item " + i, history.pinned);
    assert.equal(history.pinned[0], "item 0");
    assert.equal(history.recent[0], "item 99");
    assert.equal(history.pinned.length + history.recent.length, logic.historyLimit);
    assert.equal(logic.addText(history.recent, "item 0", history.pinned), history.recent);
    history = logic.togglePin(history, "item 0");
    assert.equal(history.pinned.length, logic.pinLimit - 1);
    assert.equal(history.recent[0], "item 0");
    assert.equal(history.pinned.length + history.recent.length, logic.historyLimit);
});
test("power and palette replies must be valid", () => {
    assert.equal(logic.validPower({profiles: ["balanced"], active: "balanced"}), true);
    assert.equal(logic.validPower({profiles: ["balanced"], active: "performance"}), false);
    assert.equal(logic.validPower({profiles: ["balanced", "balanced"], active: "balanced"}), false);
    assert.equal(logic.validPalette({accent: "#AABBCC", tint: "#ffeeff"}), true);
    assert.equal(logic.validPalette({accent: "#xyz", tint: "#ffeeff"}), false);
});
test("palette alternatives are capped, validated and deduplicated", () => {
    const primary = {accent: "#aabbcc", tint: "#ddeeff"};
    const other = {accent: "#113355", tint: "#ccddff"};
    const result = logic.paletteOptions({...primary, alternatives: [primary, {accent: "#invalid", tint: "#ffffff"}, other]});
    assert.equal(result.length, 2);
    assert.equal(result[0].accent, "#AABBCC");
    assert.equal(result[1].accent, "#113355");
    assert.equal(logic.paletteOptions({accent: "bad", tint: "#ffffff"}).length, 0);
    assert.equal(logic.paletteOptions({...primary, alternatives: [other, other, other, other]}).length, 1);
});
