// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/AccentPreview.qml"),"utf8");
const ctx=vm.createContext({});
vm.runInContext(qml.match(/    function contrastText\([^]*?\n    }/)[0],ctx);
test("contrast never rounds up across a readability threshold",()=>{
    for(let i=1000;i<=21000;i++){
        const ratio=i/1000, displayed=Number(ctx.contrastText(ratio));
        assert.ok(displayed<=ratio+1e-10);
        assert.ok(ratio-displayed<.10000001);
    }
    assert.equal(ctx.contrastText(4.499),"4.4");
    assert.equal(ctx.contrastText(4.5),"4.5");
    assert.equal(ctx.contrastText(6.999),"6.9");
    assert.equal(ctx.contrastText(7),"7.0");
});
test("nonfinite or out-of-domain ratios are not reported as valid",()=>{
    for(const r of [0,-1,NaN,Infinity,21.1,null,"4.5"])assert.equal(ctx.contrastText(r),"—");
    assert.equal(ctx.contrastText(1),"1.0");
    assert.equal(ctx.contrastText(21),"21.0");
});
