// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const logic = require("./qml_js_loader.js")("LauncherLogic.js");

test("window query plan preserves rank, order, identity and duplicate suppression", () => {
    const exact = {id:"1", title:"Firefox", appId:"other"};
    const app = {id:"2", title:"Other", appId:"org.mozilla.firefox.desktop"};
    const prefix = {id:"3", title:"Firefox settings"};
    const title = {id:"4", title:"Open Firefox"};
    const icon = {id:"5", title:"Other", icon:"firefox"};
    const rows = [icon, title, prefix, app, exact, {...exact, title:"duplicate"}, null, {}];
    assert.deepEqual(Array.from(logic.windowMatches(rows, "ＦＩＲＥＦＯＸ")),
        [exact, app, prefix, title, icon]);
    assert.deepEqual(Array.from(logic.windowMatches(rows, "")), [icon,title,prefix,app,exact]);
    assert.equal(logic.windowMatches(rows, "Firefox")[0], exact);
});

test("window query fallbacks preserve Hangul spacing, initials, layout and multi-term AND", () => {
    const korean = {id:"1", title:"파일 관리자"};
    const system = {id:"2", title:"시스템 설정"};
    const latin = {id:"3", title:"Firefox browser"};
    const mixed = {id:"4", title:"한글 문서", appId:"editor"};
    const rows = [korean,system,latin,mixed];
    for (const [q, expected] of [["파일관리자",korean],["ㅅㅅㅌ",system],
        ["ㄹㅑㄱㄷ래ㅌ",latin],["gksrmf",mixed],["문서 editor",mixed]]) {
        assert.equal(logic.matchesWindow(expected,q),true,q);
        assert.deepEqual(Array.from(logic.windowMatches(rows,q)),[expected],q);
    }
    assert.equal(logic.matchesWindow(korean,"파일 editor"),false);
    assert.deepEqual(Array.from(logic.windowMatches(rows,"missing")),[]);
});

test("query preparation avoids repeating fallback conversion across rows", () => {
    const plan = logic.prepareWindowQuery("missing");
    assert.equal(plan.fallback("missing"),plan.fallback("missing"));
    const other = logic.prepareWindowQuery("missing");
    assert.notEqual(plan.fallback("missing"),other.fallback("missing"));
});
