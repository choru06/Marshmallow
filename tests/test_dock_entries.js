// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");
const {pinnedRows} = load("DockEntries.js");
const plain = value => JSON.parse(JSON.stringify(value));

// Straightforward case-folded reference, independent of the indexed path.
function previous(pinned, runningIds, entries) {
    const rows = [];
    const add = (id, pinned) => {
        const entry = entries[String(id).toLowerCase()];
        if (!entry || rows.some(row => row.entry === entry)) return;
        const live = runningIds.find(open => entries[String(open).toLowerCase()] === entry);
        if (pinned || live) rows.push({entry, pinned, running: live || ""});
    };
    for (const id of pinned || []) add(id, true);
    for (const id of runningIds) add(id, false);
    return rows;
}

test("dock preserves first alias, pinned order, object identity and ambiguity", () => {
    const first = {id:"First"}, second = {id:"Second"}, hidden = {id:"hidden"};
    const entries = Object.assign(Object.create(null), {first, second, alias:first, ambiguous:null, hidden,
        constructor:second, "__proto__":null});
    const result = pinnedRows(["second","alias","first","ambiguous"], ["alias","first","hidden"], entries);
    assert.deepEqual(plain(result), plain([{entry:second,pinned:true,running:""},
        {entry:first,pinned:true,running:"alias"}, {entry:hidden,pinned:false,running:"hidden"}]));
    assert.equal(result[1].entry, first);
});

test("indexed dock matches the case-folded reference on 1000 deterministic cases", () => {
    let seed = 1234567;
    const random = n => ((seed = (Math.imul(seed,1664525)+1013904223)>>>0)%n);
    for (let t=0;t<1000;t++) {
        const entries=Object.create(null);
        for (let i=0;i<50;i++) {
            const entry={id:"app"+i};
            entries[entry.id]=random(8)?entry:null;
            entries["alias"+i]=entry;
        }
        const pool=Array.from({length:50},(_,i)=>["app"+i,"alias"+i,"APP"+i,"ALIAS"+i]).flat()
            .concat(["unknown","","__proto__","constructor"]);
        const pinned=Array.from({length:random(80)},()=>pool[random(pool.length)]);
        const running=Array.from({length:random(80)},()=>pool[random(pool.length)]);
        assert.deepEqual(plain(pinnedRows(pinned,running,entries)),plain(previous(pinned,running,entries)));
    }
});
module.exports = {previous};

test("mixed-case direct and alias IDs resolve without rewriting the dispatch identity", () => {
    const first = {id:"org.KDE.krita"}, second = {id:"Blender"};
    const entries = Object.assign(Object.create(null), {"org.kde.krita":first, blender:second, alias:first, ambiguous:null});
    assert.deepEqual(plain(pinnedRows(["org.KDE.krita"], ["org.KDE.krita"], entries)),
        plain([{entry:first,pinned:true,running:"org.KDE.krita"}]));
    assert.deepEqual(plain(pinnedRows([], ["ALIAS","BLENDER"], entries)),
        plain([{entry:first,pinned:false,running:"ALIAS"},{entry:second,pinned:false,running:"BLENDER"}]));
    assert.deepEqual(plain(pinnedRows(["ORG.KDE.KRITA"], ["ALIAS","org.KDE.krita"], entries)),
        plain([{entry:first,pinned:true,running:"ALIAS"}]));
    assert.deepEqual(plain(pinnedRows([], ["AMBIGUOUS"], entries)), []);
});

test("ambiguous canonical key cannot override a resolved alias or mark another app active", () => {
    const entry={id:"Editor"}, entries=Object.assign(Object.create(null),{editor:null,alias:entry});
    assert.deepEqual(plain(pinnedRows(["alias"],["EDITOR","ALIAS"],entries)),
        plain([{entry,pinned:true,running:"ALIAS"}]));
    assert.deepEqual(plain(pinnedRows(["alias"],["EDITOR"],entries)),
        plain([{entry,pinned:true,running:""}]));
    const fs=require("node:fs"), path=require("node:path");
    const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ScreenShell.qml"),"utf8");
    const start=source.indexOf("    function rowIsApp("), end=source.indexOf("\n    }",start);
    assert.ok(start>=0 && end>start);
    const matches=new Function("Artwork",source.slice(start,end+6)+";return rowIsApp;")({AppIcons:{entries}});
    assert.equal(matches({entry,running:"ALIAS"},"EDITOR"),false);
    assert.equal(matches({entry,running:"ALIAS"},"alias"),true);
});
