// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const I = require("./qml_js_loader")("SettingIntent.js");
test("navigation presses retain displayed row and command across equivalent projections",()=>{
    const row={kind:"app",key:"blender",title:"Blender",detail:"Model",workspace:3,count:2,hidden:1};
    const command=["navigate","window","1","3","abc","epoch"];
    const original=I.navigationIntent(1,row,command,true);
    assert.ok(original);
    assert.equal(I.navigationIntent(1,{...row},command.slice(),true),original);
    for (const key of Object.keys(row)) {
        const next={...row,[key]:typeof row[key]==="number"?row[key]+1:row[key]+"x"};
        assert.notEqual(I.navigationIntent(1,next,command,true),original);
    }
    for (let i=0;i<command.length;i++) {
        const next=command.slice(); next[i]+="x";
        assert.notEqual(I.navigationIntent(1,row,next,true),original);
    }
    assert.notEqual(I.navigationIntent(2,row,command,true),original);
    assert.equal(I.navigationIntent(1,row,command,false),"");
    assert.equal(I.navigationIntent(1,row,null,true),"");
    assert.equal(I.accepts(original,original,true),false);
    assert.equal(I.accepts(original,original,false),true);
    assert.equal(I.accepts("",original,false),true);
});
