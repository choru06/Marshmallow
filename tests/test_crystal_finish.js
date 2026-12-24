// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const crystal = require("./qml_js_loader")("mallow-kit/CrystalFinish.js");
const plain = v => JSON.parse(JSON.stringify(v));

test("crystals are deterministic, bounded and avoid rounded corners", () => {
    for (const w of [0,20,32,48,100,260,420,1920,7680])
        for (const h of [0,20,24,48,72,150,1080,4320])
            for (const radius of [0,4,12,24,64,4000])
                for (const detailed of [false,true])
                    for (const frost of [false,true]) {
                        const result = crystal.crystals(w,h,radius,detailed,frost);
                        assert.deepEqual(plain(result),plain(crystal.crystals(w,h,radius,detailed,frost)));
                        assert.ok(result.length <= (detailed?112:64));
                        if (w<32 || h<24) assert.equal(result.length,0);
                        const r = Math.min(radius,w/2,h/2);
                        for (const c of result) {
                            const vertices = crystal.vertices(c);
                            for (const [x,y] of vertices) {
                                assert.ok(Number.isFinite(x)&&Number.isFinite(y));
                                assert.ok(x>=0 && x<=w && y>=0 && y<=h);
                                // Conservative straight-edge band: no corner clipping.
                                assert.ok(c.side<2 ? x>=r && x<=w-r : y>=r && y<=h-r);
                                assert.ok(Math.min(x,w-x,y,h-y)<8);
                            }
                            assert.ok(c.light>=0.45 && c.light<=1);
                        }
                    }
});

test("fixed pitch grows edges without moving previously drawn crystals", () => {
    for (const frost of [false,true])
        for (const detailed of [false,true])
            for (const w of [64,80,96,112]) {
                const before=crystal.crystals(w,80,10,detailed,frost);
                const after=crystal.crystals(w+8,80,10,detailed,frost);
                for (const p of before) {
                    const q=after.find(c=>c.side===p.side&&c.index===p.index);
                    assert.ok(q);
                    assert.equal(p.x+(p.side===3?8:0),q.x);
                    assert.equal(p.y,q.y);
                    assert.equal(p.angle,q.angle);
                    assert.equal(p.size,q.size);
                }
            }
});

test("detail has a larger bounded density and frost differs from sugar", () => {
    assert.ok(crystal.crystals(1920,1080,24,true,false).length >
              crystal.crystals(1920,1080,24,false,false).length);
    assert.notDeepEqual(plain(crystal.crystals(420,150,24,true,false)),
                        plain(crystal.crystals(420,150,24,true,true)));
    for(const bad of [NaN,Infinity,undefined])
        assert.equal(crystal.crystals(bad,150,24,true,false).length,0);
});

test("paint buffers allocate exactly their sampled payload and empty geometry does not evict", () => {
    crystal.paintPlans.clear();
    const keep=crystal.paintPlan(420,150,24,true,true);
    for (const w of [32,48,64,80,100,260,420,1920])
    for (const h of [24,32,48,64,150,1080])
    for (const r of [0,4,12,24,64,4000])
    for (const detailed of [false,true]) for (const frost of [false,true]) {
        const plan=crystal.paintPlan(w,h,r,detailed,frost);
        assert.equal(plan.bytes,plan.length*8);
        assert.equal(plan.length,crystal.crystals(w,h,r,detailed,frost).length*13);
    }
    crystal.paintPlans.clear();
    const retained=crystal.paintPlan(420,150,24,true,true);
    const empty=crystal.paintPlan(32,32,16,true,false);
    for(let i=0;i<100;i++){
        const w=32+i/10;
        assert.equal(crystal.paintPlan(w,w,w/2,true,false),empty);
    }
    assert.equal(empty.bytes,0);
    assert.equal(crystal.paintPlans.size,1);
    assert.equal(crystal.paintPlan(420,150,24,true,true),retained);
    assert.ok(keep.bytes>0);
});
