// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const M=require("./qml_js_loader")("AudioMeterLogic.js");
test("observed signal and maximum stay in bounds and mirror exactly",()=>{
    for(const w of [0,1,2,3,11,12,48,128,256,1024])
        for(let p=0;p<=100;p++)
            for(let max=p;max<=100;max++){
                const a=M.signalGeometry(w,p,max,false),b=M.signalGeometry(w,p,max,true);
                assert.ok(a.fillWidth>=0&&a.fillWidth<=w+1e-9);
                assert.ok(a.markerX>=0&&a.markerX+a.markerWidth<=w+1e-9);
                assert.ok(a.thresholdX>=0&&a.thresholdX+a.markerWidth<=w+1e-9);
                assert.ok(Math.abs(a.fillWidth-w*p/100)<1e-9);
                assert.ok(Math.abs(b.fillX+a.fillWidth-w)<1e-9);
                assert.ok(Math.abs(a.markerX+b.markerX+a.markerWidth-w)<1e-9);
                assert.equal(a.markerVisible,w>=12&&max>p&&max>0);
            }
});
test("held start or stop cannot become another operation",()=>{
    const source={},other={};
    const base={run:1,source,serial:"40",accepting:true,busy:true,eligible:true};
    assert.equal(M.sameToggle(base,{...base}),true);
    for(const [key,value] of Object.entries({run:2,source:other,serial:"41",accepting:false,busy:false,eligible:false}))
        assert.equal(M.sameToggle(base,{...base,[key]:value}),false);
    assert.equal(M.sameToggle(base,null),false);
});
