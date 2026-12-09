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

test("held selection is invalid even if the observed device state returns",()=>{
    const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
    const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/AudioDevicePanel.qml"),"utf8");
    const node={id:41}, current={id:40};
    const initial={node,sink:true,current,pending:null,label:"HDMI",kind:"display"};
    const s={selectionIntent:initial,intentGeneration:0,heldIntent:null,heldGeneration:-1,
        holdingIntent:false,Logic:G,audio:{calls:[],select(sink,node){this.calls.push([sink,node]);return true}}};
    const ctx=vm.createContext(s);
    for(const n of ["beginIntent","clearIntent","finishIntent"]){
        const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,n);vm.runInContext(m[0],ctx);
    }
    s.beginIntent();
    s.selectionIntent={...initial,current:{id:42}};s.intentGeneration++;
    s.selectionIntent=initial;s.intentGeneration++;
    assert.equal(s.finishIntent(),false);
    assert.equal(s.audio.calls.length,0);
    s.beginIntent();s.selectionIntent=null;s.intentGeneration++;
    assert.equal(s.finishIntent(),false);
    s.selectionIntent=initial;s.intentGeneration++;
    assert.equal(s.finishIntent(),true);
    assert.equal(s.audio.calls.length,1);
    assert.equal(s.audio.calls[0][1],node);
});
