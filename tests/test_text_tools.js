// SPDX-License-Identifier: MIT
// No third-party packages: execute the same JS imported by production QML.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const tools = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/TextTools.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), tools);
let count = 0;
function test(name, run) { run(); count++; console.log("PASS " + name); }
function stats(text) {
    const r = tools.count(text);
    return [r.characters, r.nonSpace, r.words, r.lines, r.bytes];
}

test("empty text has no characters, words or lines", () => {
    assert.deepEqual(stats(""), [0, 0, 0, 0, 0]);
    assert.deepEqual(stats(null), [0, 0, 0, 0, 0]);
});
test("Korean text counts syllables, spaces, words, lines and UTF-8 bytes", () => {
    assert.deepEqual(stats("안녕 하세요\n말랑"), [9, 7, 3, 2, 23]);
});
test("decomposed Hangul jamo forms one visible character per syllable", () => {
    assert.equal(tools.count("한").characters, 1);
    assert.equal(tools.count("한글").characters, 2);
});
test("emoji sequences, flags, skin tones and combining marks are one character", () => {
    assert.equal(tools.count("👨‍👩‍👧‍👦").characters, 1);
    assert.equal(tools.count("🇰🇷🇯🇵").characters, 2);
    assert.equal(tools.count("🇰🇷🇯").characters, 2);
    assert.equal(tools.count("👍🏽").characters, 1);
    assert.equal(tools.count("é").characters, 1);
    assert.equal(tools.count("❤️").characters, 1);
    assert.equal(tools.count("1️⃣").characters, 1);
    assert.equal(tools.count("😀a").characters, 2);
    assert.equal(tools.count("😀").bytes, 4);
});
test("CRLF is one line break and one character", () => {
    assert.deepEqual(stats("a\r\nb"), [3, 2, 2, 2, 4]);
    assert.deepEqual(stats("a\n\nb\n"), [5, 2, 2, 4, 5]);
});
test("matches Intl.Segmenter on mixed samples when available", () => {
    if (typeof Intl.Segmenter !== "function") return;
    const seg = new Intl.Segmenter("ko", {granularity: "grapheme"});
    for (const sample of ["마시멜로 🍡 말랑!", "👩🏻‍💻 코딩 중", "naïve café", "🏳️‍🌈 무지개"])
        assert.equal(tools.count(sample).characters, [...seg.segment(sample)].length, sample);
});
console.log(`${count} text tool tests passed`);
