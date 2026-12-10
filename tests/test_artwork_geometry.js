// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("ArtworkGeometry.js");
test("cover and overshooting arrival remain inside rounded tile at any supported size",()=>{
    for (const w of [0.5,1,8,16,32,48,64,100,200])
    for (const h of [0.5,1,8,16,32,48,64,100,200])
    for (const radius of [0,4,14,24,100])
    for (const rawScale of [0,0.96,0.99,1,1.2,NaN])
    for (const rawShift of [-10,0,1,3,12,NaN]) {
        const frame=G.frame(w,h,radius), scale=G.scale(rawScale), shift=G.shift(rawShift,frame.shift);
        const r=Math.min(radius,w/2,h/2);
        const dx=(w-2*frame.inset)*scale/2, dy=(h-2*frame.inset)*scale/2;
        assert.ok(dx>0 && dy>0);
        for (const x of [w/2-dx,w/2+dx]) for (const y of [h/2-dy+shift,h/2+dy+shift]) {
            assert.ok(x>=-1e-9 && x<=w+1e-9 && y>=-1e-9 && y<=h+1e-9);
            assert.ok(Math.hypot(Math.max(0,r-x,x-w+r),Math.max(0,r-y,y-h+r))<=r+1e-9);
        }
    }
});
test("normal size retains its six-pixel inset and invalid or hidden geometry does not request artwork",()=>{
    assert.equal(G.frame(64,64,14).inset,6);
    for (const width of [0,-1,NaN,Infinity]) {
        assert.equal(G.frame(width,64,14).inset,0);
        assert.equal(G.presentation(true,true,width,64),false);
    }
    assert.equal(G.presentation(true,false,64,64),false);
    assert.equal(G.presentation(false,true,64,64),false);
    assert.equal(G.presentation(true,true,64,64),true);
});

test("compact media slot is stable while a cover loads and fits the reserved status strip",()=>{
    for (const height of [0,1,8,12,16,24,28,32,48,64,NaN,Infinity,-1]) {
        const room=Number.isFinite(height)?Math.max(0,height-8):0;
        for(const kind of ["media","timer","notice","volume","finished",""]) {
            const slot=G.compactSlot(kind,height);
            assert.equal(slot,Math.min(kind==="media"?24:18,room));
            assert.ok(slot>=0&&slot<=room);
        }
    }
    assert.equal(G.compactSlot("media",48),24);
    assert.equal(G.compactSlot("media",32),24);
    assert.equal(G.compactSlot("timer",32),18);
});

test("vertical arrival has maximal safe clearance at the actual corner circle",()=>{
    for(const w of [8,16,24,36,48,56,64,100,200])
    for(const h of [8,16,24,36,48,56,64,100,200])
    for(const radius of [0,1,4,8,14,18,24,100]){
        const p=G.frame(w,h,radius),r=Math.min(radius,w/2,h/2);
        const fits=shift=>{
            for(const x of [p.inset,w-p.inset])for(const y of [p.inset+shift,h-p.inset+shift]){
                if(x<0||x>w||y<0||y>h+1e-9)return false;
                if(Math.hypot(Math.max(0,r-x,x-w+r),Math.max(0,r-y,y-h+r))>r+1e-9)return false;
            }
            return true;
        };
        assert.ok(fits(p.shift),"safe at computed limit");
        assert.ok(!fits(p.shift+1e-6),"additional travel crosses contour");
        assert.ok(p.shift<=p.inset+1e-9);
    }
    assert.ok(G.frame(64,64,14).shift>3);
    assert.equal(G.frame(64,64,0).shift,6);
});
test("limited travel uses the entire easing range without an initial plateau",()=>{
    for(const budget of [0,.001,.2,1,1.9,3,4,6,NaN])
    for(const travel of [0,.5,1,3,12,64,NaN]){
        let prev=Infinity;
        const requested=Number.isFinite(travel)?Math.max(0,Math.min(3,travel)):0;
        const limit=Number.isFinite(budget)?Math.max(0,Math.min(requested,budget)):0;
        for(let i=100;i>=0;i--){
            const offset=G.arrivalOffset(requested*i/100,budget,travel);
            assert.ok(Number.isFinite(offset));
            assert.ok(Math.abs(offset-limit*i/100)<1e-12);
            assert.ok(offset<=prev+1e-12);
            if(limit>0&&i<100)assert.ok(offset<prev);
            prev=offset;
        }
        assert.equal(G.arrivalOffset(Infinity,budget,travel),0);
        assert.equal(G.arrivalOffset(-1,budget,travel),0);
    }
});
