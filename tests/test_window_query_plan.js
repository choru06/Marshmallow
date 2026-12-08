// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader.js");

test("window queries reuse keyboard conversion across rows and skip it on a spacing match", () => {
    const logic = load("LauncherLogic.js");
    const query = "파일관리자";
    const original = logic.keyboardText;
    let conversions = 0;
    logic.keyboardText = text => {
        if (text === query) ++conversions;
        return original(text);
    };
    const matching = {id: "match", title: "파일 관리자", appId: "files"};
    assert.deepEqual(Array.from(logic.windowMatches([matching], query)), [matching]);
    assert.equal(conversions, 0);

    const misses = Array.from({length: 20}, (_, i) => ({
        id: String(i), title: "Project " + i, appId: "editor"
    }));
    assert.deepEqual(Array.from(logic.windowMatches([matching, ...misses], query)), [matching]);
    assert.equal(conversions, 1);
});

test("window queries keep rank and quarantine both rows of a repeated ID", () => {
    const logic = load("LauncherLogic.js");
    const exact = {id: "exact", title: "Firefox", appId: "other"};
    const app = {id: "app", title: "Other", appId: "org.mozilla.firefox.desktop"};
    const prefix = {id: "prefix", title: "Firefox settings", appId: "other"};
    const title = {id: "title", title: "Open Firefox", appId: "other"};
    const icon = {id: "icon", title: "Other", appId: "other", icon: "firefox"};
    const duplicate = {...exact, id: "duplicate"};
    // Even a malformed second row quarantines the ID.
    const rows = [icon, title, prefix, duplicate, app, exact, {id: duplicate.id}, null];
    const ranked = Array.from(logic.windowMatches(rows, "ＦＩＲＥＦＯＸ"));
    assert.deepEqual(ranked, [exact, app, prefix, title, icon]);
    assert.equal(ranked[0], exact);
    assert.deepEqual(Array.from(logic.windowMatches(rows, "")), [icon, title, prefix, app, exact]);
});

test("window queries preserve phrase and per-window multi-term Hangul recovery", () => {
    const logic = load("LauncherLogic.js");
    const korean = {id: "files", title: "파일 관리자", appId: "files"};
    const system = {id: "settings", title: "시스템 설정", appId: "settings"};
    const latin = {id: "browser", title: "Firefox browser", appId: "browser"};
    const mixed = {id: "editor", title: "한글 문서", appId: "editor"};
    const rows = [korean, system, latin, mixed];
    for (const [query, expected] of [["파일관리자", korean], ["ㅅㅅㅌ", system],
        ["ㄹㅑㄱㄷ래ㅌ", latin], ["gksrmf", mixed], ["editor 문서", mixed]]) {
        assert.deepEqual(Array.from(logic.windowMatches(rows, query)), [expected], query);
    }
    assert.deepEqual(Array.from(logic.windowMatches(rows, "파일 editor")), []);
});

test("window matching keeps the additional normalization used after search parsing", () => {
    const logic = load("LauncherLogic.js");
    const row = {id: "greek", title: "ΐ", appId: "editor"};
    assert.deepEqual(Array.from(logic.windowMatches([row], "Ϊ\u0301")), [row]);
});
