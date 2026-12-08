const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/SessionExtrasLogic.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
const logic = vm.runInNewContext(source + "\n({addText, togglePin, historyLimit, pinLimit, validPower, validPalette, paletteOptions, filterHistory, indexHistory, filterIndexedHistory, nextAfterRemoval, clearRecorded, previewTarget, toggleActionsTarget, adjacentRecord})");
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

test("clipboard search matches all words, normalizes Unicode and preserves original values", () => {
    const history = {"pinned":["내일 오전 회의","한글"],"recent":["회의\n내일","foo\nBAR","다른 기록"]};
    const original = JSON.stringify(history);
    for (const entry of [
    {
        "query": "회의  내일",
        "pinnedOnly": false,
        "expect": [
            "내일 오전 회의",
            "회의\n내일"
        ]
    },
    {
        "query": "ＦＯＯ bar",
        "pinnedOnly": false,
        "expect": [
            "foo\nBAR"
        ]
    },
    {
        "query": "한글",
        "pinnedOnly": false,
        "expect": [
            "한글"
        ]
    },
    {
        "query": "",
        "pinnedOnly": true,
        "expect": [
            "내일 오전 회의",
            "한글"
        ]
    },
    {
        "query": "  \n\t",
        "pinnedOnly": false,
        "expect": [
            "내일 오전 회의",
            "한글",
            "회의\n내일",
            "foo\nBAR",
            "다른 기록"
        ]
    },
    {
        "query": "없는 값",
        "pinnedOnly": false,
        "expect": []
    },
    {
        "query": "내일 회의",
        "pinnedOnly": true,
        "expect": [
            "내일 오전 회의"
        ]
    }
]) {
        assert.deepEqual(Array.from(logic.filterHistory(history, entry.query, entry.pinnedOnly)), entry.expect, entry.query);
    }
    assert.equal(JSON.stringify(history), original);
});
test("clipboard deletion chooses a surviving neighbor without changing the list", () => {
    for (const [values, removed, expected] of [[["a","b","c"],"b","c"],[["a","b"],"b","a"],[["a"],"a",""],[["a"],"missing",""]]) {
        const original = values.slice();
        assert.equal(logic.nextAfterRemoval(values, removed), expected);
        assert.deepEqual(values, original);
    }
});

test("clipboard bulk clear preserves pins and refuses stale confirmation", () => {
    const original = {pinned: ["a", "b"], recent: ["x", "y"]};
    const keep = logic.clearRecorded(original, original, true);
    assert.equal(keep.pinned, original.pinned);
    assert.equal(keep.recent.length, 0);
    assert.equal(original.recent.length, 2);
    const all = logic.clearRecorded(original, original, false);
    assert.equal(all.pinned.length, 0);
    assert.equal(all.recent.length, 0);
    for (const changed of [
        {pinned: original.pinned, recent: ["new", ...original.recent]},
        logic.togglePin(original, "x"), logic.togglePin(original, "a"),
        {pinned: [], recent: []}, {...original}
    ]) {
        assert.equal(logic.clearRecorded(changed, original, true), changed);
        assert.equal(logic.clearRecorded(changed, original, false), changed);
    }
    assert.equal(logic.clearRecorded(original, null, true), original);
    assert.equal(logic.clearRecorded(original, original, "true"), original);
    assert.equal(logic.clearRecorded(keep, keep, true), keep);
    assert.equal(logic.clearRecorded(all, all, false), all);
});


test("repeated current clipboard selection is a no-op, but an older selection is promoted", () => {
    const recent = ["current", "older"];
    const snapshot = {pinned: ["saved"], recent};
    assert.equal(logic.addText(recent, "current", snapshot.pinned), recent);
    assert.equal(logic.addText(recent, "saved", snapshot.pinned), recent);
    const changed = logic.addText(recent, "older", snapshot.pinned);
    assert.notEqual(changed, recent);
    assert.deepEqual(Array.from(changed), ["older", "current"]);
    assert.equal(logic.clearRecorded(snapshot, snapshot, false).recent.length, 0);
});


test("clipboard preview is bound to a visible recorded value and never normalizes it", () => {
    const raw = "  첫 줄\n\t<b>literal</b>\n" + "긴 텍스트 ".repeat(200);
    const other = "다른 기록";
    const visible = [raw, other];
    assert.equal(logic.previewTarget(visible, raw, true), raw);
    assert.equal(logic.previewTarget([other], raw, true), "");
    assert.equal(logic.previewTarget(visible, raw.trim(), true), "");
    assert.equal(logic.previewTarget(visible, raw, false), "");
    assert.equal(logic.previewTarget(visible, raw, 1), "");
    assert.equal(logic.previewTarget(null, raw, true), "");
    assert.equal(logic.previewTarget(visible, null, true), "");
    assert.deepEqual(visible, [raw, other]);
});


test("compact clipboard actions select exactly one visible original record", () => {
    const raw = "  한글\n\t<b>literal</b> ";
    const visible = [raw,"two","three"];
    assert.equal(logic.toggleActionsTarget(visible,"",raw,true),raw);
    assert.equal(logic.toggleActionsTarget(visible,raw,raw,true),"");
    assert.equal(logic.toggleActionsTarget(visible,raw,"two",true),"two");
    assert.equal(logic.toggleActionsTarget(visible,raw,raw.trim(),true),raw);
    assert.equal(logic.toggleActionsTarget(["two"],raw,"missing",true),"");
    assert.equal(logic.toggleActionsTarget(visible,raw,"two",false),"");
    assert.deepEqual(visible,[raw,"two","three"]);
});
test("clipboard arrow navigation follows exact visible values without wrapping or activating", () => {
    const rows = ["first","second","third"];
    assert.equal(logic.adjacentRecord(rows,"",1),"first");
    assert.equal(logic.adjacentRecord(rows,"first",1),"second");
    assert.equal(logic.adjacentRecord(rows,"second",-1),"first");
    assert.equal(logic.adjacentRecord(rows,"first",-1),"");
    assert.equal(logic.adjacentRecord(rows,"third",1),"");
    assert.equal(logic.adjacentRecord(rows,"missing",1),"");
    assert.equal(logic.adjacentRecord(rows,"second",2),"");
    assert.equal(logic.adjacentRecord([],"",1),"");
    assert.deepEqual(rows,["first","second","third"]);
});

test("clipboard search index preserves original values, pin order and snapshot boundaries", () => {
    const original = {pinned:[" ＦＯＯ 한글 "], recent:["foo\nBAR", "한글", "other"]};
    const index = logic.indexHistory(original);
    for (const query of ["", "  ", "ＦＯＯ", "foo bar", "한글", "없는 값"]) {
        for (const pinnedOnly of [false, true])
            assert.deepEqual(logic.filterIndexedHistory(index, query, pinnedOnly),
                logic.filterHistory(original, query, pinnedOnly));
    }
    const updated = logic.togglePin(original,"foo\nBAR");
    const replacement = logic.indexHistory(updated);
    assert.deepEqual(Array.from(logic.filterIndexedHistory(replacement,"foo",true)),[" ＦＯＯ 한글 ","foo\nBAR"]);
    const cleared = logic.indexHistory(logic.clearRecorded(updated,updated,false));
    assert.equal(logic.filterIndexedHistory(cleared,"foo",false).length,0);
    assert.deepEqual(Array.from(logic.filterIndexedHistory(index,"foo",true)),[" ＦＯＯ 한글 "]);
    assert.equal(logic.filterIndexedHistory(null,"foo",false).length,0);
});

test("literal clipboard search preserves case, spacing, punctuation and Unicode spelling", () => {
    const history = {pinned:["Render A", "Cafe\u0301", "a  b"], recent:["render a","A Render","Render\nA","Café","a b","<b>Render A</b>"]};
    const index = logic.indexHistory(history);
    for (const [query,pinnedOnly,expected] of [
        ["Render A",false,["Render A","<b>Render A</b>"]],
        ["Render A",true,["Render A"]],
        ["render a",false,["render a"]],
        ["a  b",false,["a  b"]],
        ["  ",false,["a  b"]],
        ["Café",false,["Café"]],
        ["Cafe\u0301",false,["Cafe\u0301"]],
        ["<b>",false,["<b>Render A</b>"]],
        ["",false,history.pinned.concat(history.recent)]
    ]) {
        assert.deepEqual(Array.from(logic.filterHistory(history,query,pinnedOnly,true)),expected,query);
        assert.deepEqual(Array.from(logic.filterIndexedHistory(index,query,pinnedOnly,true)),expected,query);
    }
    assert.deepEqual(Array.from(logic.filterHistory(history,"render a",false)),["Render A","render a","A Render","Render\nA","<b>Render A</b>"]);
    assert.equal(history.pinned[1],"Cafe\u0301");
});
