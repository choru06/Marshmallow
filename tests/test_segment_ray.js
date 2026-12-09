// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {load,randomCases,grid}=require("./segment_ray_fixture");
const ref=require("./segment_ray_reference");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/SegmentGeometry.js"),"utf8");
const api=load(source);
test("corner contact preserves quantized translation with fewer fit evaluations",()=>{
    let calls=0;
    const g=load(source,()=>++calls);
    const args=[g.pose(0,3,300,.035,false),300,48,92,40,0,-6,-6];
    assert.deepEqual(g.pullPose(...args),{x:-2.828125,y:-2.828125,scaleX:1,scaleY:1});
    assert.equal(calls,6);
});
test("seeded and grid contact transforms match original 12-step solver exactly",()=>{
    let n=0;
    for(const values of randomCases(api,120000)){
        assert.deepEqual(api.pullPose(...values),ref.pullPose(...values));n++;
    }
    for(const values of grid(api)){
        assert.deepEqual(api.pullPose(...values),ref.pullPose(...values));n++;
    }
    assert.equal(n,363000);
});
test("invalid and extreme finite inputs retain original fallback semantics",()=>{
    for(const w of [Number.MIN_VALUE,.001,48,65536,1e100,Number.MAX_VALUE])
    for(const h of [.001,48,1e100])for(const v of [-1e100,-6,-.000000001,0,6,1e100]){
        const args=[api.pose(0,3,w,.035,false),w,h,Math.max(.0001,w/3-8),Math.max(.0001,h-8),0,v,v];
        const a=api.pullPose(...args),b=ref.pullPose(...args);
        assert.deepEqual(a,b);
    }
});
