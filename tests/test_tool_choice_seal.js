// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ToolChoice.qml"),"utf8");
function load() {
    const m=source.match(/^( +)function stampLayout\([^]*?\n\1}/m);
    assert.ok(m,"production stamp geometry");
    const ctx=vm.createContext({});
    vm.runInContext(m[0],ctx);
    return ctx.stampLayout;
}
test("choice seal uses a bounded inline or separate vertical reservation",()=>{
    const plan=load();
    for(const width of [0,12,16,24,40,48,64,72,80,100,180,380,NaN,Infinity])
    for(const size of [0,12,16,24,42,64,NaN,Infinity])
    for(const font of [0,12,15,42,84,NaN,Infinity])
    for(const gap of [0,4,8,16,NaN,Infinity]){
        const p=plan(width,size,font,gap);
        const w=Number.isFinite(width)?Math.max(0,width):0;
        const s=Number.isFinite(size)?Math.max(0,size):0;
        const g=Number.isFinite(gap)?Math.max(0,gap):0;
        const minText=Number.isFinite(font)?Math.max(24,Math.ceil(font*2)):24;
        assert.ok(p.size>=0&&p.size<=w&&p.size<=s);
        assert.ok(p.inlineReserve>=0&&p.inlineReserve<=w);
        assert.ok(p.bottomReserve>=0);
        if(p.mode==="inline"){
            assert.equal(p.size,s);
            assert.equal(p.inlineReserve,s+2*g);
            assert.ok(w-p.inlineReserve>=minText);
            assert.equal(p.bottomReserve,0);
        }else if(p.mode==="stacked"){
            assert.equal(p.inlineReserve,0);
            assert.equal(p.bottomReserve,p.size+g);
            assert.ok(p.size>=16);
            assert.ok(w<s+2*g+minText);
        }else{
            assert.equal(p.mode,"none");
            assert.equal(p.size,0);
            assert.equal(p.inlineReserve,0);
            assert.equal(p.bottomReserve,0);
            assert.ok(Math.min(w,s)<16);
        }
    }
    assert.equal(plan(48,42,42,8).mode,"stacked");
    assert.equal(plan(320,42,42,8).mode,"inline");
    assert.equal(plan(8,42,42,8).mode,"none");
});
