// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/AccentPreview.qml"),"utf8");
const ctx=vm.createContext({});
for(const n of ["contrastText","textScaleFor"]){
    const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
    assert.ok(m,n);vm.runInContext(m[0],ctx);
}
test("contrast display never rounds a failed threshold upward",()=>{
    for(let i=1000;i<=21000;i++){
        const ratio=i/1000;
        const displayed=parseFloat(ctx.contrastText(ratio));
        assert.ok(displayed<=ratio);
        assert.ok(ratio-displayed<.10000001);
        for(const threshold of [3,4.5,7])if(ratio<threshold)assert.ok(displayed<threshold);
    }
    for(const value of [0,22,NaN,Infinity,null,undefined,"4.5"])assert.equal(ctx.contrastText(value),"확인 불가");
});
test("preview text scale respects explicit draft, live fallback and normalized bounds",()=>{
    for(const draft of [0,.9,1,1.15,1.3,2,NaN,undefined,null,"1.3"])
    for(const live of [0,.9,1,1.3,2,NaN,undefined]){
        const expected=Math.max(.9,Math.min(1.3,Number.isFinite(draft)?draft:Number.isFinite(live)?live:1));
        assert.equal(ctx.textScaleFor(draft,live),expected);
    }
});
