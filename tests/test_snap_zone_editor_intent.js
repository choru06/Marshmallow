// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("./qml_js_loader")("SnapZoneLogic.js");
test("field changes include invalid pending input but not equivalent percentages", () => {
    const row = {name:"main",bounds:[0,0,5000,10000]};
    assert.equal(L.fieldsChanged(row,"main",["0","0","50.00","100"]),false);
    assert.equal(L.fieldsChanged(row,"other",["0","0","50","100"]),true);
    for (const value of ["","-1","50.01","100.001","bad"])
        assert.equal(L.fieldsChanged(row,"main",["0","0",value,"100"]),true);
    assert.equal(L.fieldsChanged(null,"",[]),false);
});
test("only the captured slot receives a valid new revision", () => {
    const ids = ["creative","development","everyday"];
    const slots = ids.map(id=>({id,revision:"missing",count:0}));
    for (const id of ids) {
        const rows=L.preset(id), revision="a".repeat(64);
        const next=L.updateSlot(slots,id,revision,rows);
        for (let i=0;i<ids.length;i++) {
            if (ids[i]===id) {
                assert.equal(next[i].revision,revision);
                assert.equal(next[i].count,rows.length);
            } else assert.equal(next[i],slots[i]);
        }
        assert.equal(L.updateSlot(slots,id,"missing",rows),null);
        assert.equal(L.updateSlot(slots,id,"bad",rows),null);
    }
    assert.equal(L.updateSlot(slots,"unknown","a".repeat(64),[]),null);
    assert.equal(L.validRevision("missing",[],true),true);
    assert.equal(L.validRevision("missing",L.preset("creative"),true),false);
    assert.equal(L.validRevision("missing",[],false),false);
    assert.equal(L.validSlots(Array(3)),false);
    const sparse=[0,0,5000,10000]; delete sparse[0];
    assert.equal(L.validBounds(sparse),false);
});
