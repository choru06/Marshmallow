// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/WeatherWidget.qml"),"utf8");
const ctx=vm.createContext({});
vm.runInContext(qml.match(/    function readingColumns\([^]*?\n    }/)[0],ctx);
test("weather observation uses its measured width, not a fixed breakpoint",()=>{
    for(const w of [0,48,80,100,111,112,160,200,260,300,500,NaN])
    for(const t of [0,30,80,100,160,240,NaN])
    for(const g of [0,6,12,24,NaN]){
        const s=n=>Number.isFinite(n)?Math.max(0,n):0;
        const pair=100+s(g);
        const expected=s(w)>=pair+s(g)+Math.max(80,Math.ceil(s(t))+2)?3:s(w)>=pair?2:1;
        assert.equal(ctx.readingColumns(w,t,g),expected);
    }
});
test("each exact threshold reserves both 48px actions and the measured readout",()=>{
    assert.equal(ctx.readingColumns(111,80,12),1);
    assert.equal(ctx.readingColumns(112,80,12),2);
    assert.equal(ctx.readingColumns(245,120,12),2);
    assert.equal(ctx.readingColumns(246,120,12),3);
});
