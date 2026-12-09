// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const Reach = require("./qml_js_loader")("ReachLayout.js");

test("hand alignment stays on output, mirrors and keeps existing off placement",()=>{
    let cases=0;
    for (let width=240;width<=1600;width+=17)
    for (const inset of [0,8,12,20])
    for (const panel of [1,48,Math.floor(width/2),width-2*inset,width]) {
        const left=Reach.horizontal(width,panel,inset,"left",25);
        const right=Reach.horizontal(width,panel,inset,"right",25);
        assert.ok(left>=0 && right>=0 && left+panel<=width && right+panel<=width);
        assert.equal(left+right,width-panel);
        assert.equal(Reach.horizontal(width,panel,inset,"off",25),25);
        cases++;
    }
    assert.equal(cases,1620);
});

test("shorter viewport never overrides minimum, landscape, full app or unsupported page",()=>{
    let cases=0;
    for(const width of [240,320,480,600,800,1024,1440])
    for(const height of [320,480,719,720,800,1000,1200,1600])
    for(const inset of [8,12])
    for(const mode of ["off","left","right"])
    for(const page of ["controls","appearance","windows","apps","tools","capture"])
    for(const minimum of [0,200,560,800,2000]) {
        const available=Math.max(1,height-2*inset);
        const actual=Reach.availableHeight(width,height,inset,mode,page,minimum);
        const eligible=mode!=="off" && width<height && height>=720 && ["controls","appearance"].includes(page);
        assert.ok(actual>=1 && actual<=available);
        assert.equal(actual,eligible ? Math.min(available,Math.max(560,minimum,Math.floor(height*0.64))) : available);
        cases++;
    }
    assert.equal(cases,10080);
});
