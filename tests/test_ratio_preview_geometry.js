// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const math = require("./qml_js_loader")("ToolMath.js");

test("crop diagram preserves exact pixel offsets and common scale", () => {
    for (const w of [1,3,17,603,1920,10000000])
        for (const h of [1,5,1080,10000000])
            for (const rw of [1,4,9,16,10000000])
                for (const rh of [1,3,9,16])
                    for (const viewport of [1,48,120,300,640]) {
                        const result=math.centerCrop(String(w),String(h),String(rw),String(rh));
                        const p=math.ratioPreviewGeometry(viewport,120,w,h,result,null);
                        if(!result.ok){assert.equal(p,null);continue;}
                        assert.ok(p.scale>0 && Number.isFinite(p.scale));
                        assert.ok(Math.abs((p.output.x-p.source.x)-result.left*p.scale)<1e-8);
                        assert.ok(Math.abs((p.output.y-p.source.y)-result.top*p.scale)<1e-8);
                        assert.ok(p.output.x+p.output.width<=p.source.x+p.source.width+1e-8);
                        assert.ok(p.output.y+p.output.height<=p.source.y+p.source.height+1e-8);
                        assert.equal(p.legible,[p.source,p.output].every(r=>r.width>=3&&r.height>=3));
                    }
});

test("resize and fit panels share scale and never overlap or exceed the viewport", () => {
    for(const w of [1,3,480,1920,10000000])
        for(const h of [1,5,640,1080,10000000])
            for(const bw of [1,100,1024,10000000])
                for(const bh of [1,100,1024,10000000])
                    for(const upscale of [false,true])
                        for(const vw of [1,48,144,640]) {
                            const result=math.fitSize(String(w),String(h),String(bw),String(bh),upscale);
                            const p=math.ratioPreviewGeometry(vw,120,w,h,result,{width:bw,height:bh});
                            if(!result.ok){assert.equal(p,null);continue;}
                            assert.ok(p!==null);
                            for(const r of [p.source,p.output,p.limit])
                                assert.ok(r.x>=-1e-8&&r.y>=-1e-8&&r.x+r.width<=vw+1e-8&&r.y+r.height<=120+1e-8);
                            assert.ok(p.source.x+p.source.width<=p.limit.x+1e-8);
                            assert.ok(Math.abs(p.source.width/w-p.output.width/result.width)<1e-8);
                            assert.ok(Math.abs(p.source.height/h-p.output.height/result.height)<1e-8);
                            assert.ok(p.output.width<=p.limit.width+1e-8&&p.output.height<=p.limit.height+1e-8);
                        }
    const result=math.resize("1920","1080","1280","width");
    const p=math.ratioPreviewGeometry(300,120,1920,1080,result,null);
    assert.ok(Math.abs(p.output.width/p.source.width-2/3)<1e-10);
});

test("invalid coordinates and tiny visual geometry do not invent pixels", () => {
    const crop=math.centerCrop("1920","1080","1","1");
    for(const width of [0,-1,NaN,Infinity,Number.MIN_VALUE]) assert.equal(math.ratioPreviewGeometry(width,120,1920,1080,crop,null),null);
    assert.equal(math.ratioPreviewGeometry(300,120,1920,1080,{...crop,left:9999},null),null);
    assert.equal(math.ratioPreviewGeometry(300,120,1920,1080,crop,{width:1,height:1}),null);
    const extreme=math.centerCrop("10000000","1","10000000","1");
    const p=math.ratioPreviewGeometry(300,120,10000000,1,extreme,null);
    assert.ok(p.output.height<1);
    assert.equal(p.legible,false);
});
