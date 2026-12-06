#!/usr/bin/env node
// SPDX-License-Identifier: MIT
// The beginner guide search: every word, title or body, case and Hangul form ignored.
const test = require("node:test");
const assert = require("node:assert/strict");
const load = require("./qml_js_loader");
const search = load("TipSearch.js");
const plain = value => JSON.parse(JSON.stringify(value));

const tips = [
    ["view-grid", "앱 바", "아래 가운데 손잡이를 누르면 열립니다."],
    ["notifications", "알림", "팝업을 옆으로 밀면 보관하고, 목록에서 밀면 지웁니다."],
    ["edit-find", "검색창", "\"타이머 10\", \"메모\", 계산식도 됩니다."],
    ["configure", "제스처와 움직임", "Esc나 Delete 키를 쓸 수 있습니다."]
];
const titles = query => plain(search.filter(tips, query)).map(tip => tip[1]);

test("a blank query keeps the original array", () => {
    assert.equal(search.filter(tips, ""), tips);
    assert.equal(search.filter(tips, "   \t "), tips);
    assert.equal(search.filter(tips, undefined), tips);
});

test("title and body are both searched", () => {
    assert.deepEqual(titles("알림"), ["알림"]);
    assert.deepEqual(titles("손잡이"), ["앱 바"]);
});

test("every word must appear, in any order and across title and body", () => {
    assert.deepEqual(titles("알림 팝업"), ["알림"]);
    assert.deepEqual(titles("팝업   알림"), ["알림"]);
    assert.deepEqual(titles("알림 손잡이"), []);
    assert.deepEqual(titles("타이머 메모"), ["검색창"]);
});

test("case and full-width forms are ignored", () => {
    assert.deepEqual(titles("delete"), ["제스처와 움직임"]);
    assert.deepEqual(titles("ESC"), ["제스처와 움직임"]);
    assert.deepEqual(titles("ＤＥＬＥＴＥ"), ["제스처와 움직임"]);
});

test("decomposed Hangul matches composed text and the other way round", () => {
    const decomposed = "알림".normalize("NFD");
    assert.notEqual(decomposed, "알림");
    assert.deepEqual(titles(decomposed), ["알림"]);
    const stored = [["x", "메모".normalize("NFD"), "본문"]];
    assert.equal(search.filter(stored, "메모").length, 1);
});

test("queries are plain text, not patterns", () => {
    assert.deepEqual(titles(".*"), []);
    assert.deepEqual(titles("\"타이머"), ["검색창"]);
    assert.deepEqual(titles("없는팁"), []);
});

test("malformed input does not throw", () => {
    assert.deepEqual(plain(search.filter(null, "알림")), []);
    assert.deepEqual(plain(search.filter([null, 3, ["x", "알림", "본문"]], "알림")), [["x", "알림", "본문"]]);
});
