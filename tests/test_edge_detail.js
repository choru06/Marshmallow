// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const edge = require("./qml_js_loader")("EdgeDetail.js");

test("edge plans are centred, bounded and density follows quality", () => {
    for (const length of [0,24,48,72,100,260,420,1920,3840,7680])
        for (const margin of [0,4,12,24,48,100,4000])
            for (const pitch of [9,10,13])
                for (const cap of [18,35,70,90,96]) {
                    const detail = edge.edgePlan(length,margin,pitch,cap,true);
                    const balanced = edge.edgePlan(length,margin,pitch,cap,false);
                    assert.ok(balanced.count <= detail.count);
                    assert.ok(balanced.count <= Math.floor(cap/2));
                    for (const [plan,spacing,max] of [[detail,pitch,cap],[balanced,pitch*1.6,Math.floor(cap/2)]]) {
                        assert.ok(Number.isInteger(plan.count) && plan.count >= 0 && plan.count <= max);
                        if (!plan.count) continue;
                        assert.ok(plan.step >= spacing - 1e-9);
                        const first = plan.start, last = first + (plan.count-1)*plan.step;
                        assert.ok(first >= margin && last <= length-margin+1e-9);
                        assert.ok(Math.abs(first+last-length)<1e-8);
                        assert.ok(Math.abs(first-margin-plan.step/2)<1e-8);
                    }
                }
});

test("long edges use the whole span instead of truncating at the cap", () => {
    for (const detailed of [false,true]) {
        const plan = edge.edgePlan(7680,40,10,96,detailed);
        assert.equal(plan.count,detailed?96:48);
        assert.ok(plan.start < 150);
        assert.ok(plan.start+(plan.count-1)*plan.step > 7530);
    }
});

test("invalid and corner-only inputs return an empty finite plan", () => {
    for (const args of [[NaN,4,9,18],[Infinity,4,9,18],[100,-1,9,18],
        [100,4,0,18],[100,4,9,0],[48,24,9,18],[100,50,9,18]])
        assert.deepEqual({...edge.edgePlan(...args,true)},{count:0,start:0,step:0});
});

test("ornaments respect corner clearance and never stack", () => {
    for(const w of [0,72,99,100,120,180,260,420,7680])
    for(let r=0;r<=w/2;r+=1) {
        const p=edge.ornamentPlan(w,r);
        assert.ok(p.count>=0&&p.count<=9);
        if(!p.count)continue;
        assert.ok(p.start>=r+8-1e-9);
        assert.ok(p.start+(p.count-1)*p.step<=w-r-8+1e-9);
        assert.ok(p.count===1||p.step>=18-1e-9);
    }
    assert.equal(edge.ornamentPlan(100,50).count,0);
    assert.equal(edge.edgePlan(500,0,10,1,false).count,0);
});
test("edge motifs fit their straight-edge envelopes under one total budget", () => {
    for(const w of [0,8,16,24,32,48,72,100,260,1920,7680])
    for(const h of [0,8,16,24,32,48,72,100,1080])
    for(const radius of [0,4,12,24,48,4000])
    for(const [pitch,budget,extent,inset] of [[18,12,5,5.5],[12,34,4,5]]) {
        const p=edge.perimeterPlan(w,h,radius,pitch,budget,extent,inset);
        const r=Math.min(radius,w/2,h/2);
        assert.ok(p.length<=budget);
        for(const [i,v] of p.entries()){
            assert.ok(v.x>=extent&&v.x<=w-extent&&v.y>=extent&&v.y<=h-extent);
            const along=v.side<2?v.x:v.y, length=v.side<2?w:h;
            assert.ok(along>=r+extent-1e-9&&along<=length-r-extent+1e-9);
            if(i&&p[i-1].side===v.side){
                const previous=v.side<2?p[i-1].x:p[i-1].y;
                assert.ok(along-previous>=pitch-1e-9);
            }
        }
    }
});
