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
test("controls are grapheme boundaries even beside combining marks and ZWJ", () => {
    for (const control of ["\t", "\u0000", "\u0085", "\u2028", "\u2029", "\r", "\n"]) {
        assert.equal(tools.graphemes(control + "\u0301"), 2, JSON.stringify(control));
        assert.equal(tools.graphemes("a\u200d" + control + "b"), 3, JSON.stringify(control));
    }
    const mixed = tools.count("a\u200d\r\nb");
    assert.equal(mixed.characters, 3);
    assert.equal(mixed.lines, 2);
    assert.equal(mixed.bytes, 7);
    assert.equal(tools.graphemes("\r\n\u0301"), 2);
});
test("excluding spaces preserves the original grapheme boundaries", () => {
    for (const [value, total, nonSpace] of [
        ["🇰 🇷", 3, 2], ["ᄒ ᅡ ᆫ", 5, 3], ["a \u0301", 2, 2],
        [" \u0301", 1, 1], ["🇰\r\n🇷", 3, 2], [" \t\r\n\u00a0\u3000", 5, 0],
        ["👩🏻‍💻 \t🇰🇷", 4, 2], ["a\u0085b", 3, 3]
    ]) {
        const result = tools.count(value);
        assert.equal(result.characters, total, JSON.stringify(value));
        assert.equal(result.nonSpace, nonSpace, JSON.stringify(value));
    }
});
test("single traversal retains whitespace, word, line and byte contracts", () => {
    const value = "A\r\n한\rB\n😀\t\u00a0C\u2028D\u2029E\uFEFFF";
    const result = tools.count(value);
    assert.equal(result.characters, tools.graphemes(value));
    assert.equal(result.words, value.split(/\s+/).filter(Boolean).length);
    assert.equal(result.lines, value.split(/\r\n|\r|\n/).length);
    assert.equal(result.bytes, Buffer.byteLength(value, "utf8"));
    assert.equal(tools.count("\ud800").bytes, 3);
});
test("long mixed text retains exact character, byte and line totals", () => {
    const unit = "안녕 👩🏻‍💻 café\r\n";
    const repetitions = 20000;
    const value = unit.repeat(repetitions);
    const one = tools.count(unit);
    assert.deepEqual(stats(value), [one.characters * repetitions, one.nonSpace * repetitions,
        one.words * repetitions, (one.lines - 1) * repetitions + 1, one.bytes * repetitions]);
});
test("every ASCII pair preserves the five statistics", () => {
    for (let a = 0; a < 128; ++a) for (let b = 0; b < 128; ++b) {
        const text = String.fromCharCode(a, b);
        assert.deepEqual(stats(text), [text === "\r\n" ? 1 : 2, text.replace(/\s/g, "").length,
            text.split(/\s+/).filter(Boolean).length, text.split(/\r\n|\r|\n/).length, 2], JSON.stringify(text));
    }
});
test("ASCII text avoids Unicode grapheme classification", () => {
    const original = tools.isExtend;
    let calls = 0;
    tools.isExtend = cp => { calls++; return original(cp); };
    try {
        const unit = "let value = 42;\r\n\t";
        const repetitions = 10000;
        assert.deepEqual(stats(unit.repeat(repetitions)), [17 * repetitions, 12 * repetitions,
            4 * repetitions, repetitions + 1, 18 * repetitions]);
        assert.equal(calls, 0);
        assert.deepEqual(stats("e\u0301 한😀"), [4, 3, 2, 1, 11]);
        assert.ok(calls > 0);
    } finally { tools.isExtend = original; }
});
test("ZWJ joins only pictographic sequences, not ordinary text", () => {
    for (const [text, expected] of [
        ["a\u200db", 2], ["한\u200d글", 2], ["😀\u200da", 2],
        ["a\u200d😀", 2], ["\u200d😀", 2], ["😀\u200d\u200d😀", 2],
        ["😀\u200d\u0301😀", 2], ["😀\u0301\u200d😀", 1],
        ["👩🏻‍💻", 1], ["🏳️‍🌈", 1], ["❤️‍🔥", 1], ["©\u200d™", 1],
        ["🇰\u200d🇷", 2], ["1️⃣\u200d😀", 2], ["😀\u200d한", 2]
    ]) {
        assert.deepEqual(stats(text), [expected, expected, 1, 1, Buffer.byteLength(text)], JSON.stringify(text));
    }
});
test("intervening marks stop adjacent Hangul and regional indicator rules", () => {
    for (const [text, expected] of [
        ["ᄒ\u0301ᅡ", 2], ["하\u0301ᆫ", 2], ["가\u0301ᆨ", 2],
        ["🇰\u0301🇷", 2], ["🇰🇷\u0301🇯🇵", 2], ["🇰🇷🇯🇵🇺", 3],
        ["한", 1], ["각", 1], ["각ᅡ", 2]
    ]) {
        assert.deepEqual(stats(text), [expected, expected, 1, 1, Buffer.byteLength(text)], JSON.stringify(text));
    }
});

test("Unicode 16 multilingual combining, spacing, prepend and Indic linker boundaries", () => {
    for (const [value, expected] of [
        ["שָׁ", 1], ["مُ", 1], ["か\u3099", 1], ["ก\u0e34", 1],
        ["का", 1], ["क्ष", 1], ["क्\u200dष", 1], ["क्\u200cष", 2],
        ["क्\u093eष", 2], ["\u0600a", 1], ["a\u200b\u0301", 3],
        ["a\u00ad\u0301", 3], ["😀\u093e\u200d😀", 2],
        ["😀\u05b0\u200d😀", 1], ["\u{16D63}\u{16D67}", 1],
        ["\uA97Dᅡ", 2], ["a\u1ABF", 1]
    ]) {
        const r = tools.count(value);
        assert.equal(r.characters, expected, JSON.stringify(value));
        assert.equal(r.bytes, Buffer.byteLength(value, "utf8"));
    }
});
test("mixed multilingual clusters agree with Intl on deterministic combinations", () => {
    if (typeof Intl.Segmenter !== "function") return;
    const seg = new Intl.Segmenter("ko", {granularity:"grapheme"});
    const parts = ["a","한","ᄀ","ᅡ","ᆨ","😀","🇰","🇷","\u200d","\u200c","\u0301",
        "\u05b0","\u064f","\u093e","क","ष","्","\u0600","\u200b","\r","\n"," "];
    let seed = 0x12345678;
    for (let i = 0; i < 3000; ++i) {
        let value = "";
        for (let j = 0; j < 8; ++j) {
            seed = (Math.imul(seed,1664525) + 1013904223) >>> 0;
            value += parts[seed % parts.length];
        }
        assert.equal(tools.graphemes(value), [...seg.segment(value)].length, JSON.stringify(value));
    }
});

test("mixed simple runs preserve complex boundaries and skip repeated classification", () => {
    const original = tools.isExtend;
    let calls = 0;
    tools.isExtend = cp => { calls++; return original(cp); };
    try {
        const unit = "한글 Blender 3D project 001\r\n";
        const s = unit.repeat(1000) + "👩🏻‍💻";
        const one = tools.count(unit);
        calls = 0;
        assert.deepEqual(stats(s), [one.characters * 1000 + 1,
            one.nonSpace * 1000 + 1, one.words * 1000 + 1,
            (one.lines - 1) * 1000 + 1, Buffer.byteLength(s)]);
        assert.ok(calls <= 6, "simple runs must not enter the full classification path: " + calls);
    } finally { tools.isExtend = original; }
    for (const [s, expected] of [
        ["\u0600한A", 2], ["ᄀ가Aᆨ", 3], ["a\r\n\u0301한A", 5],
        ["😀\u200d한A", 3], ["한A\u0301", 2], ["🇰한A🇷", 4],
        ["\u0600 \u0301aB", 3], ["क्\u200dष한A", 3]
    ]) assert.equal(tools.count(s).characters, expected, JSON.stringify(s));
});

test("explicit case and canonical normalization preserve line separators", () => {
    assert.equal(tools.transform("Straße\r\n한글", "upper"), "STRASSE\r\n한글");
    assert.equal(tools.transform("CAFÉ\n한글", "lower"), "café\n한글");
    assert.equal(tools.transform("한 e\u0301", "nfc"), "한 é");
});
test("line cleanup preserves content and intentional final newline", () => {
    assert.equal(tools.transform("  a  \r\n\t b\t\r", "trim-lines"), "a\nb\n");
    assert.equal(tools.transform("a\r\n \r\nb\r\n\r\n", "remove-empty"), "a\nb\n");
    assert.equal(tools.transform(" \t\n\n", "remove-empty"), "");
    assert.equal(tools.transform("a\r\nb\rc\n", "lf"), "a\nb\nc\n");
});
test("exact deduplication and deterministic sorting do not silently trim or case-fold", () => {
    assert.equal(tools.transform("b\r\na\r\nb\r\nA\r\n a\r\n", "unique-lines"), "b\na\nA\n a\n");
    assert.equal(tools.transform("b\nA\na\nb\n", "sort-lines"), "A\na\nb\nb\n");
    assert.equal(tools.transform("b\n\nb\n", "unique-lines"), "b\n\n");
    assert.equal(tools.transform("b\n\na", "sort-lines"), "\na\nb");
});
test("transform rejects unknown operations and oversized input or expanded output", () => {
    assert.equal(tools.transform("a", "unknown"), null);
    assert.equal(tools.transform(null, "upper"), null);
    assert.equal(tools.transform("a".repeat(100001), "upper"), null);
    assert.equal(tools.transform("ß".repeat(50001), "upper"), null);
    assert.equal(tools.transform("a".repeat(100000), "upper").length, 100000);
    assert.equal(tools.transform("", "upper"), "");
});
test("preview is bounded without splitting a UTF-16 surrogate pair", () => {
    assert.equal(tools.previewText("x".repeat(1999) + "😀z"), "x".repeat(1999));
    assert.equal(tools.previewText("한글"), "한글");
    assert.equal(tools.previewText("x".repeat(2001)).length, 2000);
    assert.equal(tools.previewText("a\n".repeat(100)), "a\n".repeat(20));
    assert.equal(tools.previewText("a\r\n".repeat(100)), "a\r\n".repeat(20));
});


test("long complex scan caches only scalar properties, not boundary state", () => {
    const original = tools.isExtend, originalIndic = tools.isIndicConsonant;
    let extend = 0, indic = 0;
    const unit = "क्‍ष \u0301한👩🏻‍💻🇰🇷\r\n";
    const expected = stats(unit), repeats = 600;
    tools.isExtend = cp => { extend++; return original(cp); };
    tools.isIndicConsonant = cp => { indic++; return originalIndic(cp); };
    try {
        assert.deepEqual(stats(unit.repeat(repeats)), [expected[0]*repeats,
            expected[1]*repeats,expected[2]*repeats,(expected[3]-1)*repeats+1,expected[4]*repeats]);
        assert.ok(extend < 64 && indic < 64, "classification repeated: "+extend+"/"+indic);
        const prior=extend;
        stats(unit.repeat(repeats));
        assert.equal(extend,prior*2);
    } finally { tools.isExtend=original; tools.isIndicConsonant=originalIndic; }
});
test("direct-mapped property collisions never reuse another code point", () => {
    // U+0301 and U+0700 share a slot, but only the former is Extend.
    assert.equal((0x301 ^ (0x301 >>> 10)) & 1023, (0x700 ^ (0x700 >>> 10)) & 1023);
    const units=["a\u0301\r\n","a\u0700\r\n","क्‍ष\r\n","🇰🇷\r\n","👩🏻‍💻\r\n",
        "\ud800\r\n","\u0600a\r\n","한\r\n"];
    const expected=[0,0,0,1,0];
    for(const unit of units) {
        const one=stats(unit);
        for(let i=0;i<5;i++) expected[i]+=(one[i]-(i===3?1:0))*100;
    }
    assert.deepEqual(stats(units.join("").repeat(100)),expected);
});


test("medium complex scans retain a bounded per-scan memo before page warmup", () => {
    const fresh = vm.createContext({});
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/TextTools.js"), "utf8")
        .replace(/^\.pragma library\s*$/m, ""), fresh);
    const original = fresh.isExtend;
    let calls = 0;
    fresh.isExtend = cp => { calls++; return original(cp); };
    const value = "क्‍ष é 👩🏻‍💻\r\n".repeat(20);
    assert.ok(value.length >= 256 && value.length < 1024);
    const first = JSON.stringify(fresh.count(value));
    assert.equal(fresh.unicodePages, null);
    assert.ok(calls > 0 && calls < 32);
    const prior = calls;
    assert.equal(JSON.stringify(fresh.count(value)), first);
    assert.equal(calls, prior * 2);
});


test("natural line sorting compares numeric runs without losing the original text", () => {
    const input = "frame10\r\nframe02\rframe2\nFrame2\nframe002-a\nframe2-z\n한글10\n한글2\n";
    const expected = "Frame2\nframe2\nframe02\nframe002-a\nframe2-z\nframe10\n한글2\n한글10\n";
    assert.equal(tools.transform(input,"sort-natural"),expected);
    assert.equal(tools.transform("b\nA\na\nb\n","sort-lines"),"A\na\nb\nb\n");
    assert.equal(tools.transform("frame10\nframe2\nframe2","sort-natural"),"frame2\nframe2\nframe10");
    assert.equal(tools.transform("e\u03012\né10\né2","sort-natural"),"e\u03012\né2\né10");
});
test("natural sorting is exact for digit runs larger than any JS integer", () => {
    const low = "9".repeat(1200), high = "1"+"0".repeat(1200);
    const padded = "0".repeat(100)+low;
    const input = [high,padded,low,"0","00","000"].join("\n");
    assert.equal(tools.transform(input,"sort-natural"),["0","00","000",low,padded,high].join("\n"));
    assert.equal(tools.transform("x".repeat(100001),"sort-natural"),null);
    assert.equal(tools.transform("","sort-natural"),"");
});
test("natural sorting matches an independent BigInt comparison on generated numeric lists", () => {
    let seed = 12345;
    const rand = n => {seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed%n;};
    const rows = Array.from({length:2000},()=>({
        a:String(rand(10000)).padStart(1+rand(7),"0"),
        b:String(rand(10000)).padStart(1+rand(7),"0")
    })).map(x=>({...x,line:"asset"+x.a+"-frame"+x.b}));
    const expected=rows.slice().sort((a,b)=>{
        for(const key of ["a","b"]){
            const av=BigInt(a[key]),bv=BigInt(b[key]);
            if(av!==bv)return av<bv?-1:1;
        }
        return a.a.length-b.a.length||a.b.length-b.b.length;
    }).map(x=>x.line).join("\n");
    assert.equal(tools.transform(rows.map(x=>x.line).join("\n"),"sort-natural"),expected);
});
