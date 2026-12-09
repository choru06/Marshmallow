// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("SegmentGeometry.js");
test("logical positions and area stay bounded in LTR and RTL",()=>{
    for (const count of [1,2,3,7,16]) for(const width of [0,24,48,320,1024])
        for(let i=0;i<=500;++i) for(const stretch of [0,.01,.035,.2]) {
            const index=(count+1)*i/500-1;
            const a=G.pose(index,count,width,stretch,false), b=G.pose(index,count,width,stretch,true);
            const size=Math.max(0,width/count-8);
            for(const p of [a,b]){
                assert.ok(Number.isFinite(p.x));
                assert.ok(Math.abs(p.scaleX*p.scaleY-1)<1e-12);
                assert.ok(p.x+size/2-size*p.scaleX/2>=-1e-9);
                assert.ok(p.x+size/2+size*p.scaleX/2<=width+1e-9);
            }
            assert.ok(Math.abs(a.x+b.x+size-width)<1e-9);
        }
});
test("keyboard wrapping is safe for empty and arbitrary signed indices",()=>{
    assert.equal(G.wrap(0,0),-1);
    assert.equal(G.wrap(1.5,3),-1);
    for(let n=1;n<=20;++n) for(let i=-100;i<=100;++i){
        const v=G.wrap(i,n);
        assert.ok(v>=0&&v<n);
        assert.equal((i-v)%n || 0,0);
    }
});

test("invalid or empty inputs never produce a non-finite transform or phantom index", () => {
    for (const count of [0,-1,NaN,Infinity,1.5,"3",Number.MAX_SAFE_INTEGER+1]) {
        assert.equal(G.wrap(0,count),-1);
        for (const width of [0,48,320,NaN,Infinity])
            for (const mirrored of [false,true])
                assert.deepEqual(JSON.parse(JSON.stringify(G.pose(0,count,width,.035,mirrored))),
                    {x:0,scaleX:1,scaleY:1});
    }
    for (const width of [0,-1,NaN,Infinity]) {
        const p=G.pose(1,3,width,.035,false);
        assert.equal(p.x,0); assert.equal(p.scaleX,1); assert.equal(p.scaleY,1);
    }
    assert.equal(G.wrap(Number.MAX_SAFE_INTEGER+1,3),-1);
    assert.equal(G.wrap(Number.MAX_SAFE_INTEGER-1,Number.MAX_SAFE_INTEGER),Number.MAX_SAFE_INTEGER-1);
    assert.equal(G.wrap(-1,Number.MAX_SAFE_INTEGER),Number.MAX_SAFE_INTEGER-1);
});
