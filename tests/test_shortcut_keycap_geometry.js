// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../companion-shell/ShortcutGuide.qml"),"utf8");
const ctx=vm.createContext({});
vm.runInContext(qml.match(/    function capGeometry\([^]*?\n    }/)[0],ctx);
test("key cap and its plus sign fit without overlapping at all viewport widths",()=>{
    for(const w of [0,1,8,16,24,48,80,160,320,NaN])
    for(const n of [0,8,24,48,120,240,NaN])
    for(const p of [0,4,12,24,50,NaN])for(const g of [0,4,8,NaN]){
        const a=ctx.capGeometry(w,n,p,g),limit=Number.isFinite(w)?w:0;
        assert.ok(Object.values(a).filter(v=>typeof v==="number").every(Number.isFinite));
        assert.ok(a.width>=0&&a.width<=limit);
        assert.ok(a.faceWidth>=0&&a.plusWidth>=0&&a.plusWidth<=a.width);
        if(a.faceWidth>0)assert.ok(a.faceX+a.faceWidth<=a.width+1e-9);
        if(a.stacked)assert.equal(a.faceX,0);
        else if(a.faceWidth>0)assert.ok(a.faceX>=a.plusWidth);
    }
});
test("wide keys keep the original in-line shape and narrow keys keep their sign",()=>{
    assert.deepEqual({...ctx.capGeometry(200,80,12,4)},{width:96,stacked:false,plusWidth:12,faceWidth:80,faceX:16});
    assert.deepEqual({...ctx.capGeometry(24,80,12,4)},{width:24,stacked:true,plusWidth:12,faceWidth:24,faceX:0});
    assert.equal(ctx.capGeometry(40,80,0,4).faceWidth,40);
    assert.match(qml,/objectName: "shortcutKeyText"[^]*?wrapMode: Text.WrapAnywhere/);
});
