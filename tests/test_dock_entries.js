// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");
const {pinnedRows} = load("DockEntries.js");
const plain = value => JSON.parse(JSON.stringify(value));

// The pre-indexing implementation, kept as an oracle for output equivalence.
function previous(pinned, runningIds, entries) {
    const rows = [];
    const add = (id, pinned) => {
        const entry = entries[String(id).toLowerCase()];
        if (!entry || rows.some(row => row.entry === entry)) return;
        const own = String(entry.id).toLowerCase();
        const live = runningIds.find(open => open === own || entries[open] === entry);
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

test("indexed dock matches the previous algorithm on 1000 deterministic cases", () => {
    let seed = 1234567;
    const random = n => ((seed = (Math.imul(seed,1664525)+1013904223)>>>0)%n);
    for (let t=0;t<1000;t++) {
        const entries=Object.create(null);
        for (let i=0;i<50;i++) {
            const entry={id:"app"+i};
            entries[entry.id]=random(8)?entry:null;
            entries["alias"+i]=entry;
        }
        const pool=Array.from({length:50},(_,i)=>["app"+i,"alias"+i,"APP"+i]).flat()
            .concat(["unknown","","__proto__","constructor"]);
        const pinned=Array.from({length:random(80)},()=>pool[random(pool.length)]);
        const running=Array.from({length:random(80)},()=>pool[random(pool.length)]);
        assert.deepEqual(plain(pinnedRows(pinned,running,entries)),plain(previous(pinned,running,entries)));
    }
});
module.exports = {previous};
