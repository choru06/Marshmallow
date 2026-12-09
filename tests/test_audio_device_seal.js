// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("AudioDeviceLogic.js");
test("the device status slot remains bounded and text yields before the name",()=>{
    for(const w of [0,1,16,48,80,120,180,240,360,800,NaN])
    for(const label of [0,16,48,100,240,NaN])
    for(const mark of [0,8,16,32,NaN])
    for(const gap of [0,6,16,NaN])
    for(const name of [0,48,88,180,NaN]){
        const s=G.deviceStatusSlot(w,label,mark,gap,name);
        const safe=v=>Number.isFinite(v)?Math.max(0,v):0;
        assert.ok(s.width>=0&&s.width<=safe(w));
        if(s.showText)assert.ok(s.width+safe(name)+safe(gap)<=safe(w));
        else assert.equal(s.width,Math.min(safe(w),safe(mark)));
    }
});
test("selection belongs to the exact observed device and default request",()=>{
    const a={node:{id:1},sink:true,current:{id:2},pending:null,label:"USB",kind:"speaker"};
    assert.equal(G.sameDeviceIntent(a,{...a}),true);
    for(const [k,v] of Object.entries({node:{id:1},sink:false,current:{id:2},pending:{id:1},label:"other",kind:"display"}))
        assert.equal(G.sameDeviceIntent(a,{...a,[k]:v}),false);
    assert.equal(G.sameDeviceIntent(a,null),false);
});
