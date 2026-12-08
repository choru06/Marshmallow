// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const tools = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/TextTools.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), tools);
function stats(text) {
    const r = tools.count(text);
    return [r.characters, r.nonSpace, r.words, r.lines, r.bytes];
}

test("composed Korean and ASCII use the simple counting path", () => {
    const original = tools.isExtend;
    let calls = 0;
    tools.isExtend = cp => { calls++; return original(cp); };
    try {
        const unit = "한글 Blender 3D\r\n\t";
        const repetitions = 10000;
        assert.deepEqual(stats(unit.repeat(repetitions)), [15 * repetitions, 11 * repetitions,
            3 * repetitions, repetitions + 1, 20 * repetitions]);
        assert.equal(calls, 0);
        // Each of these requires the original Unicode boundary logic.
        for (const text of ["각", "한", "한\u0301", "한👩🏻‍💻", "한\u00a0글", "한\ud800"]) {
            calls = 0;
            tools.count(text);
            assert.ok(calls > 0, JSON.stringify(text));
        }
    } finally { tools.isExtend = original; }
});

test("every composed Hangul syllable retains all five statistics", () => {
    for (let cp = 0xac00; cp <= 0xd7a3; ++cp) {
        const ch = String.fromCharCode(cp);
        assert.deepEqual(stats(ch), [1, 1, 1, 1, 3]);
        assert.deepEqual(stats(ch + "\r\n" + ch + " A"), [5, 3, 3, 2, 10]);
    }
});

test("complex boundaries around composed syllables still follow the Unicode path", () => {
    for (const [text, expected] of [
        ["ᄀ가", 1], ["각", 1], ["가ᅡ", 1], ["각ᅡ", 2],
        ["한\u0301", 1], ["한\u200d😀", 2], ["한🇰🇷", 2],
        ["한\r\n\u0301", 3], ["한\u3000글", 3], ["한\ud800", 2]
    ]) {
        assert.equal(tools.count(text).characters, expected, JSON.stringify(text));
        assert.equal(tools.count(text).bytes, Buffer.byteLength(text, "utf8"));
    }
});
