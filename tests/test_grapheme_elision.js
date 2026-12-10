// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader");
const api = load("TextTools.js");

test("every cut in a mixed string agrees with ICU grapheme boundaries", () => {
    const segmenter = new Intl.Segmenter("ko", {granularity: "grapheme"});
    const samples = ["", "abc", "한글", "a\r\nb", "한글", "👩🏻‍💻🇰🇷🇯", "e\u0301",
        "1️⃣❤️🏳️‍🌈", "क्‍ष", "\u0600a\u0301", "각각ᅡ", "a\ud800b\udfff", "\r\n\u0301", "a\u200d😀"];
    const unit = samples.join(" ");
    samples.push(unit, unit.repeat(12), "a".repeat(78) + "👩🏻‍💻" + "z".repeat(100));
    for (const value of samples) {
        const ends = [0, ...Array.from(segmenter.segment(value), part => part.index + part.segment.length)];
        for (let limit = 0; limit <= value.length + 1; limit++) {
            const end = ends.filter(n => n <= limit).pop();
            assert.equal(api.graphemePrefix(value, limit), value.slice(0, end), JSON.stringify({value,limit}));
            const expected = limit === 0 ? "" : value.length <= limit ? value
                : value.slice(0, ends.filter(n => n <= limit - 1).pop()) + "…";
            assert.equal(api.elideGraphemes(value, limit), expected);
        }
    }
});

test("80-unit titles keep whole clusters and never exceed the old display budget", () => {
    for (const cluster of ["한", "e\u0301", "👩🏻‍💻", "🇰🇷", "1️⃣"]) {
        for (let n = 70; n <= 81; n++) {
            const prefix = "x".repeat(n);
            const value = prefix + cluster + " suffix".repeat(2);
            const result = api.elideGraphemes(value, 80);
            const expected = n >= 79 ? "x".repeat(79) : prefix + (n+cluster.length<=79 ? cluster + value.slice(n+cluster.length,79) : "");
            assert.equal(result, expected + "…");
            assert.ok(result.length <= 80);
        }
    }
    assert.equal(api.elideGraphemes("한".repeat(80),80), "한".repeat(80));
    assert.equal(api.elideGraphemes("abc",1),"…");
    for (const limit of [0,-1,NaN,Infinity,1.5]) assert.equal(api.elideGraphemes("abc",limit),"");
});

test("an oversized single cluster does not require reading the hidden tail", () => {
    const cold = load("TextTools.js");
    let calls = 0;
    const original = cold.isExtend;
    cold.isExtend = cp => { ++calls; return original(cp); };
    const input = "a" + "\u0301".repeat(1000000);
    assert.equal(cold.elideGraphemes(input,80),"…");
    assert.ok(calls <= 81, String(calls));
    assert.equal(cold.unicodePages,null);
    assert.equal(cold.graphemePrefix("한".repeat(1000000),79),"한".repeat(79));
});
