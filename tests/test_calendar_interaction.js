// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const G = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/CalendarInteraction.js"), "utf8").replace(/^\.pragma library\s*$/m, ""), G);

test("horizontal arrows follow physical neighbours in both directions", () => {
    for (const direction of [-1,1]) {
        assert.equal(G.horizontalDelta(direction,false),direction);
        assert.equal(G.horizontalDelta(direction,true),-direction);
    }
    for (const direction of [0,2,NaN,null]) assert.equal(G.horizontalDelta(direction,true),0);
});
test("reveal is bounded, retains a visible date, and exposes the complete cell when possible", () => {
    for (const origin of [-80,0,60]) for (const cell of [44,48,61])
    for (const viewport of [0,1,44,80,190,300,500])
    for (const current of [origin-50,origin,origin+40,origin+100,origin+400,NaN])
    for (let column=0;column<7;column++) {
        const extent=7*cell, left=origin+column*cell;
        const next=G.reveal(current,origin,extent,viewport,left,cell);
        assert.ok(Number.isFinite(next));
        assert.ok(next>=origin&&next<=origin+Math.max(0,extent-viewport));
        if(viewport>=cell){
            assert.ok(next<=left+1e-9&&next+viewport>=left+cell-1e-9);
            if(current>=origin&&current<=origin+Math.max(0,extent-viewport)
               &&current<=left&&current+viewport>=left+cell)assert.equal(next,current);
        }
    }
});
test("date actions reflow before losing their reading space or touch widths", () => {
    for(const w of [0,48,80,104,120,190,240,300,400,800,NaN])
    for(const today of [0,48,80,120,200,NaN])
    for(const copy of [0,48,80,120,200,NaN])
    for(const font of [12,15,25,36,NaN]){
        const n=G.actionColumns(w,today,copy,font,8);
        const safe=x=>Number.isFinite(x)?Math.max(0,x):0;
        const actions=Math.max(48,safe(today))+Math.max(48,safe(copy))+8;
        const reading=Math.max(96,6*safe(font));
        assert.equal(n,safe(w)>=actions+reading+8?3:safe(w)>=actions?2:1);
    }
});

test("date action slots are bounded without a layout polish or recreated controls",()=>{
    for(const w of [0,1,47,48,80,103,104,120,180,240,330,600])
    for(const a of [48,80,104,160,NaN])
    for(const b of [48,65,120,200,NaN])
    for(const font of [15,24,36])
    for(const rtl of [false,true]){
        const p=G.actionSlots(w,a,b,font,8,rtl);
        assert.equal(p.columns,G.actionColumns(w,a,b,font,8));
        for(const prefix of ["reading","today","copy"]){
            assert.ok(p[prefix+"Width"]>=0);
            assert.ok(p[prefix+"X"]>=-1e-9);
            assert.ok(p[prefix+"X"]+p[prefix+"Width"]<=w+1e-9);
            if(prefix!=="reading"&&w>=48)assert.ok(p[prefix+"Width"]>=48-1e-9);
        }
        if(p.columns>=2)assert.ok(rtl?p.copyX+p.copyWidth<=p.todayX+1e-9:p.todayX+p.todayWidth<=p.copyX+1e-9);
        const mirror=G.actionSlots(w,a,b,font,8,!rtl);
        assert.ok(Math.abs(mirror.copyX+p.copyX+p.copyWidth-w)<1e-9);
        for(const rh of [0,40,240]){
            const v=G.actionRows(p.columns,rh,48,64,4);
            assert.ok(v.readingY>=0&&v.readingY+rh<=v.height);
            assert.ok(v.todayY>=0&&v.todayY+48<=v.height);
            assert.ok(v.copyY>=0&&v.copyY+64<=v.height);
            if(p.columns<3)assert.ok(v.todayY>=rh);
            if(p.columns===1)assert.ok(v.copyY>=v.todayY+48);
        }
    }
});


test("calendar action geometry follows the current panel before a hidden row is polished",()=>{
    const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/CalendarWidget.qml"),"utf8");
    const binding=qml.match(/readonly property var slots: ([\s\S]*?)\n\s*readonly property int columns:/);
    assert.ok(binding,"actual selection action binding exists");
    const plan=new Function("width","layout","calendar","todayButton","copyButton","LayoutMirroring","Interaction",
        "return "+binding[1]);
    for(const panelWidth of [48,96,104,180,240,300,330,600])
    for(const staleWidth of [0,48,180,330,600])
    for(const font of [15,24,36])
    for(const rtl of [false,true]){
        const today={implicitWidth:Math.max(48,font*2+28)},copy={implicitWidth:Math.max(48,font*2+28)};
        const actual=plan(staleWidth,{width:panelWidth},{width:panelWidth,theme:{typeScale:{control:font}}},
            today,copy,{enabled:rtl},G);
        const expected=G.actionSlots(panelWidth,today.implicitWidth,copy.implicitWidth,font,8,rtl);
        assert.deepEqual(actual,expected);
        assert.ok(actual.todayWidth>=48 && actual.copyWidth>=48);
        assert.ok(actual.todayX+actual.todayWidth<=panelWidth+1e-9 && actual.copyX+actual.copyWidth<=panelWidth+1e-9);
    }
});
