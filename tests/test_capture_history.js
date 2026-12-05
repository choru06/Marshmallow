const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/CaptureHistory.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
const logic = vm.runInNewContext(source + "\n({remember, find, limit})");
function shot(i, folder = "/pictures/Screenshots") {
    const file = "marshmallow-20261205-123456-" + i + ".png";
    return {file, folder, path: folder + "/" + file, url: "file://" + folder + "/" + file};
}
test("recent captures are newest first and bounded", () => {
    let history = [];
    for (let i = 0; i < 20; i++) history = logic.remember(history, shot(i));
    assert.equal(history.length, 8);
    assert.equal(logic.limit, 8);
    assert.deepEqual(Array.from(history, row => row.path), Array.from({length: 8}, (_, i) => shot(19 - i).path));
});
test("same path moves to the front without changing the old list", () => {
    const old = [shot(1), shot(2)];
    const next = logic.remember(old, shot(2));
    assert.deepEqual(Array.from(next, row => row.path), [shot(2).path, shot(1).path]);
    assert.deepEqual(old, [shot(1), shot(2)]);
});
test("same basename in different folders remains distinct", () => {
    const first = shot(1), second = shot(1, "/other/Screenshots");
    const history = logic.remember([first], second);
    assert.equal(logic.find(history, first.path), first);
    assert.equal(logic.find(history, second.path), second);
    assert.equal(logic.find(history, first.file), null);
});
test("unknown, expired or empty selection never becomes the latest capture", () => {
    const history = [shot(1)];
    for (const key of ["", null, undefined, shot(0).path, {}, 1]) assert.equal(logic.find(history, key), null);
    assert.equal(logic.find([], shot(1).path), null);
});
