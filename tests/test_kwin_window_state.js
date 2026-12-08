// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const dir = path.join(__dirname, "../companion-shell/window-state");
const logicSource = fs.readFileSync(path.join(dir, "WindowStateLogic.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
const logic = new Function(logicSource + "\nreturn {parseLine, screenState, summarizeApps: typeof summarizeApps === 'function' ? summarizeApps : undefined, collectAttentionIds: typeof collectAttentionIds === 'function' ? collectAttentionIds : undefined, sameIds: typeof sameIds === 'function' ? sameIds : undefined, sameCounts: typeof sameCounts === 'function' ? sameCounts : undefined};")();

test("KWin has no authority over an output not yet present in its snapshot", () => {
    const fallback = {expanded: true, fullscreen: true};
    const feed = {ready: true, showingDesktop: false, screens: {old: {maximized: false, fullscreen: false, windows: 0}}};
    assert.deepEqual(logic.screenState(feed, "new", fallback), {
        source: "tasks", steady: false, expanded: true, fullscreen: true, showingDesktop: false, windows: -1
    });
    assert.equal(logic.screenState(feed, "old", fallback).expanded, false);
    assert.equal(logic.screenState({...feed, showingDesktop: true}, "new", fallback).expanded, false);
    assert.equal(logic.screenState({...feed, showingDesktop: true}, "new", fallback).steady, true);
});
test("zero observed windows cannot fill an output", () => {
    for (const state of [{maximized:true,fullscreen:false}, {maximized:false,fullscreen:true}]) {
        assert.equal(logic.parseLine(JSON.stringify({ok:true,showingDesktop:false,screens:{a:{...state,windows:0}}})), null);
        assert.ok(logic.parseLine(JSON.stringify({ok:true,showingDesktop:false,screens:{a:{...state,windows:1}}})));
    }
    assert.ok(logic.parseLine('{"ok":true,"showingDesktop":false,"screens":{"a":{"maximized":false,"fullscreen":false,"windows":0}}}'));
});
test("KWin snapshot treats prototype-like output names as ordinary identities", () => {
    const source = fs.readFileSync(path.join(dir, "windowstate.js"), "utf8");
    const desktop = {id:"1"};
    const screens = ["__proto__", "constructor", "DP-1"].map(name => ({name}));
    const windows = screens.map(output => ({output, normalWindow:true, onAllDesktops:true, maximizeMode:3}));
    const signal = {connect() {}};
    let report;
    const workspace = {screens, windowList: () => windows, currentDesktop: desktop,
        windowAdded: signal, windowRemoved: signal};
    new Function("workspace", "callDBus", source)(workspace, (...args) => {report = JSON.parse(args[4]);});
    assert.deepEqual(Object.keys(report.screens), ["__proto__", "constructor", "DP-1"]);
    for (const screen of screens) assert.deepEqual(report.screens[screen.name], {maximized:true,fullscreen:false,windows:1});
});
test("app counts are exact, stable and do not rescan identities", () => {
    const rows = ["__proto__", "editor", "constructor", "editor", "", "__proto__", "toString"];
    const urgent = [false,true,true,false,true,true,false];
    let reads=0, urgentReads=0;
    const result=logic.summarizeApps(rows.length, i=>{reads++;return rows[i];}, i=>{urgentReads++;return urgent[i];});
    assert.deepEqual(result.ids, ["__proto__","editor","constructor","toString"]);
    assert.deepEqual(JSON.parse(JSON.stringify(result.counts)), JSON.parse('{"__proto__":2,"editor":2,"constructor":1,"toString":1}'));
    assert.deepEqual(result.attentionIds, ["editor","constructor","__proto__"]);
    assert.equal(reads,rows.length);
    assert.equal(urgentReads,rows.length-1);
    assert.deepEqual(logic.collectAttentionIds(rows.length,i=>rows[i],i=>urgent[i]),result.attentionIds);
    assert.equal(logic.sameIds(["a\nb"],["a","b"]),false);
    assert.equal(logic.sameCounts(result.counts,JSON.parse(JSON.stringify(result.counts))),true);
    assert.equal(logic.sameCounts(result.counts,{editor:2,constructor:1,toString:1}),false);
});
test("large app inventories have one identity read per row and stable order", () => {
    const n=10000, unique=4000;
    let reads=0;
    const result=logic.summarizeApps(n,i=>{reads++;return "app"+(i%unique);},i=>i%5===0);
    assert.equal(reads,n);
    assert.equal(result.ids.length,unique);
    assert.equal(result.counts.app0,3);
    assert.equal(result.counts.app3999,2);
    assert.equal(result.attentionIds.length,800);
    assert.equal(result.ids[3999],"app3999");
});
