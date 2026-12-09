// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");
const DockEntries = load("DockEntries.js");
const {pinnedRows,pinIndex,resolveEntry} = DockEntries;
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
    const matches=new Function("Artwork","DockEntries","scene",source.slice(start,end+6)+";return rowIsApp;")({AppIcons:{entries}},DockEntries,{standaloneMonitor:false});
    assert.equal(matches({entry,running:"ALIAS"},"EDITOR"),false);
    assert.equal(matches({entry,running:"ALIAS"},"alias"),true);
});

test("exact case-distinct desktop IDs stay distinct while ambiguous spelling fails closed", () => {
    const a={id:"Editor"}, b={id:"editor"}, c={id:"Krita"};
    const entries=Object.assign(Object.create(null),{editor:null,upper:a,lower:b,krita:c});
    const exact=Object.assign(Object.create(null),{Editor:a,editor:b,Krita:c});
    assert.equal(resolveEntry("Editor",entries,exact),a);
    assert.equal(resolveEntry("editor",entries,exact),b);
    assert.equal(resolveEntry("EDITOR",entries,exact),null);
    assert.equal(resolveEntry("KRITA",entries,exact),c);
    assert.deepEqual(plain(pinnedRows(["Editor","editor","KRITA"],["editor","UPPER","EDITOR"],entries,exact)),
        plain([{entry:a,pinned:true,running:"UPPER"},{entry:b,pinned:true,running:"editor"},{entry:c,pinned:true,running:""}]));
    assert.equal(pinIndex(["Editor","editor"],b,entries,exact),1);
    assert.equal(pinIndex(["Editor","editor"],a,entries,exact),0);
    assert.equal(pinIndex(["EDITOR"],a,entries,exact),-1);
    assert.equal(pinIndex(["UPPER"],a,entries,exact),0);
    assert.equal(pinIndex(["KRITA"],c,entries,exact),0);
});

test("folded legacy observations never impersonate exact desktop IDs", () => {
    const upper={id:"Editor"}, lower={id:"editor"}, exact={Editor:upper,editor:lower};
    const entries=Object.assign(Object.create(null),{editor:null,upper:{id:"Editor"}});
    assert.deepEqual(plain(pinnedRows(["Editor","editor"],["editor"],entries,exact,false)),
        plain([{entry:upper,pinned:true,running:""},{entry:lower,pinned:true,running:""}]));
    assert.deepEqual(plain(pinnedRows([],["editor"],entries,exact,false)),[]);
    assert.deepEqual(plain(pinnedRows(["Editor"],["UPPER"],entries,exact,false)),
        plain([{entry:upper,pinned:true,running:"UPPER"}]));
    assert.deepEqual(plain(pinnedRows(["Editor","editor"],["editor"],entries,exact,true)),
        plain([{entry:upper,pinned:true,running:""},{entry:lower,pinned:true,running:"editor"}]));
});

test("provider capability gates exact app identity for active dock state", () => {
    const upper={id:"Editor"}, lower={id:"editor"};
    const entries={editor:null},exactEntries={Editor:upper,editor:lower};
    const fs=require("node:fs"), path=require("node:path");
    const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ScreenShell.qml"),"utf8");
    const start=source.indexOf("    function rowIsApp("), end=source.indexOf("\n    }",start);
    const scene={exactAppIds:false};
    const matches=new Function("Artwork","DockEntries","scene",source.slice(start,end+6)+";return rowIsApp;")({AppIcons:{entries,exactEntries}},DockEntries,scene);
    assert.equal(matches({entry:lower},"editor"),false);
    scene.exactAppIds=true;
    assert.equal(matches({entry:upper},"Editor"),true);
    assert.equal(matches({entry:lower},"editor"),true);
    assert.equal(matches({entry:upper},"editor"),false);
    assert.equal(matches({entry:lower},"Editor"),false);
});


test("launch feedback resolves exact identity only for capable providers", () => {
    const fs=require("node:fs"), path=require("node:path");
    const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ScreenShell.qml"),"utf8");
    const start=source.indexOf("    function appIsRunning("), end=source.indexOf("\n    }",start);
    const upper={id:"Editor"}, lower={id:"editor"};
    const Artwork={AppIcons:{entries:{editor:null,upper},exactEntries:{Editor:upper,editor:lower}}};
    const scene={exactAppIds:true,runningIds:["editor"]}, runningCounts={};
    const running=new Function("Artwork","scene","runningCounts",source.slice(start,end+6)+";return appIsRunning;")(Artwork,scene,runningCounts);
    assert.equal(running("Editor"),false);
    assert.equal(running("editor"),true);
    scene.exactAppIds=false;
    assert.equal(running("editor"),false);
    scene.runningIds=["UPPER"];
    assert.equal(running("Editor"),true);
    scene.exactAppIds=true;
    scene.runningIds=["EDITOR"];
    assert.equal(running("Editor"),false);
    assert.equal(running("editor"),false);
});
