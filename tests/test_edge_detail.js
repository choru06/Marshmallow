// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const edge = require("./qml_js_loader")("mallow-kit/EdgeDetail.js");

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

test("marshmallow pore field preserves identity through resize and quality thresholds", () => {
    for (const side of [0,1,2,3]) {
        for (const radius of [0,8,24,48]) {
            for (const band of [4,7,10]) {
                for (const detail of [false,true]) {
                    let previous=[];
                    for (let length=72;length<=420;length++) {
                        const p=edge.porePlan(length,radius,band,side,detail);
                        assert.ok(p.length>=previous.length && p.length<=(detail?18:9));
                        for(let i=0;i<previous.length;i++) {
                            const a=previous[i],b=p[i];
                            for(const key of ["u","depth","width","height","softness"])
                                assert.equal(a[key],b[key]);
                            assert.ok(Math.abs(b.along-a.along-b.u)<1e-9);
                        }
                        previous=p;
                    }
                    const compact=edge.porePlan(7680,radius,band,side,false);
                    const rich=edge.porePlan(7680,radius,band,side,true);
                    assert.equal(compact.length,9);
                    assert.equal(rich.length,18);
                    assert.deepEqual(compact,rich.slice(0,compact.length));
                    assert.ok(Math.min(...rich.map(v=>v.u))<.06);
                    assert.ok(Math.max(...rich.map(v=>v.u))>.9);
                }
            }
        }
    }
});

test("pores are finite, separated and stay in the straight-edge gutter", () => {
    for(const length of [0,24,72,100,136,260,420,1920,7680])
    for(const radius of [0,4,12,24,48,4000])
    for(const band of [4,7,10])
    for(const side of [0,1,2,3])
    for(const detail of [false,true]) {
        const p=edge.porePlan(length,radius,band,side,detail);
        const margin=Math.max(radius+3,band+3);
        assert.deepEqual(p,edge.porePlan(length,radius,band,side,detail));
        assert.ok(p.length<=(detail?18:9));
        const sorted=p.slice().sort((a,b)=>a.along-b.along);
        for(const [i,v] of sorted.entries()) {
            assert.ok(Object.values(v).every(Number.isFinite));
            assert.ok(v.u>0 && v.u<1);
            assert.ok(v.along>=margin && v.along<=length-margin);
            assert.ok(v.depth>=1.16-1e-12 && v.depth<=band-1);
            assert.ok(v.width>=.72 && v.width<=1.62+1e-12 && v.height>0 && v.height<=v.width);
            assert.ok(v.softness>=.75 && v.softness<=1);
            const envelope=Math.max(v.width,v.height)/2+.30;
            assert.ok(v.depth-envelope>=0 && v.depth+envelope<=band+1e-12);
            if(i) assert.ok(v.along-sorted[i-1].along>=3);
        }
    }
    for(const args of [[NaN,0,5,0],[100,Infinity,5,0],[100,-1,5,0],[100,0,3,0],
        [100,0,11,0],[100,0,5,-1],[100,0,5,4],[100,0,5,1.5],[100,0,NaN,0]])
        assert.deepEqual(Array.from(edge.porePlan(...args,true)),[]);
    assert.ok(JSON.stringify(edge.porePlan(420,12,10,0,true))!==JSON.stringify(edge.porePlan(420,12,10,1,true)));
});

test("pore seed work is bounded across resize, band and quality changes", () => {
    const vm = require("node:vm");
    const fresh = require("./qml_js_loader")("mallow-kit/EdgeDetail.js");
    vm.runInContext(`var imulCalls=0; const oldImul=Math.imul;
        Math.imul=(...args)=>{imulCalls++;return oldImul(...args);};`, fresh);
    assert.equal(fresh.porePlan(12, 12, 4, 0, true).length, 0);
    assert.equal(fresh.imulCalls, 0);
    for (const side of [0,1,2,3])
        assert.equal(fresh.porePlan(7680, 8, 10, side, true).length, 18);
    assert.equal(fresh.imulCalls, 144);
    const before = fresh.porePlan(420, 12, 7, 0, true);
    const expected = JSON.stringify(before);
    before[0].u = -1;
    before[0].width = -1;
    before.pop();
    for (const side of [0,1,2,3])
        for (const band of [4, 5.25, 10])
            for (const detail of [false,true])
                for (const length of [72, 260, 420, 1920, 7680])
                    fresh.porePlan(length, 12, band, side, detail);
    assert.equal(fresh.imulCalls, 144, "resize must not recompute stable material seeds");
    assert.equal(JSON.stringify(fresh.porePlan(420, 12, 7, 0, true)), expected);
});
