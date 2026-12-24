// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {load,flat,geometries}=require("./crystal_seed_fixture");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/mallow-kit/CrystalFinish.js"),"utf8");
const api=load(source);
// Original geometry builder from ea85ec5a15775cec6fbdb750ffbe4d824bf0d967; leave the public plan cache unchanged.
const start=source.indexOf("function buildCrystals("),end=source.indexOf("// A crystal is a tiny diamond",start);
const reference=load(source.slice(0,start)+"function buildCrystals(width, height, radius, detailed, frost, paint) {\n    if (!Number.isFinite(width) || !Number.isFinite(height) || !Number.isFinite(radius) || width < 32 || height < 24)\n        return [];\n    var r = Math.max(0, Math.min(radius,width/2,height/2));\n    var limit = detailed ? 28 : 16;\n    var pitch = frost ? 9 : 12;\n    // Count the actual samples before allocating. The old worst-case\n    // buffer reserved 4*limit records even when every edge was rounded away.\n    var horizontalCount = sampleCount(width,r,pitch,limit);\n    var verticalCount = sampleCount(height,r,pitch,limit);\n    var result = paint ? new Float64Array(2*(horizontalCount+verticalCount)*13) : [];\n    var offset = 0;\n    var max = Math.max;\n    var cosineOf = Math.cos, sineOf = Math.sin, pi = Math.PI;\n    var hash = unit;\n    for (var side=0;side<4;side++) {\n        var horizontal = side < 2;\n        var length = horizontal ? width : height;\n        var margin = r + 4;\n        var span = length - margin * 2;\n        if (span < 6) continue;\n        var step = max(pitch,span/limit);\n        var count = horizontal ? horizontalCount : verticalCount;\n        for (var i=0;i<count;i++) {\n            var seed = 1 + side*4096 + i*17 + (frost ? 8192*2 : 0);\n            var along = margin + step*(i+0.5+(hash(seed)-0.5)*0.48);\n            var size = (frost ? 0.55 : 0.75) + hash(seed+1)*(frost ? 0.7 : 0.85);\n            var inset = size+0.8+hash(seed+2)*1.8;\n            var x = horizontal ? along : side===2 ? inset : width-inset;\n            var y = horizontal ? side===0 ? inset : height-inset : along;\n            var angle = (hash(seed+3)-0.5)*pi;\n            var light = 0.45+0.55*hash(seed+4);\n            var facet = i%3!==0;\n            if (!paint) {\n                result.push({side:side,index:i,x:x,y:y,size:size,angle:angle,light:light,facet:facet});\n            } else if (facet) {\n                var cosine = cosineOf(angle), sine = sineOf(angle);\n                var ux=cosine*size, uy=sine*size;\n                var vx=-sine*size*0.68, vy=cosine*size*0.68;\n                result[offset++]=x; result[offset++]=y; result[offset++]=size; result[offset++]=light;\n                result[offset++]=1; result[offset++]=x+ux; result[offset++]=y+uy;\n                result[offset++]=x+vx; result[offset++]=y+vy; result[offset++]=x-ux;\n                result[offset++]=y-uy; result[offset++]=x-vx; result[offset++]=y-vy;\n            } else {\n                result[offset++]=x; result[offset++]=y; result[offset++]=size; result[offset++]=light;\n                offset+=9;\n            }\n        }\n    }\n    return paint ? Object.freeze({length:offset,bytes:result.byteLength,\n        at:function(index){return index < offset ? result[index] : undefined;}}) : result;\n}\n\n"+source.slice(end));
test("resizing does not repeat immutable hash or trig calculations",()=>{
    let hashes=0,trig=0;
    const math=Object.create(Math);
    math.imul=(...args)=>{hashes++;return Math.imul(...args);};
    for(const name of ["sin","cos"])math[name]=(...args)=>{trig++;return Math[name](...args);};
    const g=load(source,math);
    g.paintPlan(1920,1080,24,true,false);g.paintPlan(1920,1080,24,true,true);
    assert.ok(hashes>0&&trig>0);
    hashes=trig=0;
    for(let i=0;i<64;i++)g.paintPlan(1921+i,1080,24,true,i%2===0);
    assert.equal(hashes,0);assert.equal(trig,0);assert.equal(g.seedCount(),224);
    assert.equal(g.paintPlans.size,32);
});
test("geometry and flat paint plans exactly preserve previous seed arithmetic",()=>{
    let count=0;
    for(const args of geometries()){
        const a=api.paintPlan(...args),b=reference.paintPlan(...args);
        assert.equal(a.bytes,b.bytes);assert.deepEqual(flat(a),flat(b));
        assert.deepEqual(api.crystals(...args),reference.crystals(...args));count++;
    }
    assert.equal(count,6152);
    assert.equal(api.seedCount(),224);
});
test("public crystal mutation cannot poison seed reuse",()=>{
    const g=load(source),args=[420,150,24,true,true];
    const result=g.crystals(...args),expected=reference.crystals(...args);
    result[0].size=999;result[0].angle=999;result[0].light=999;
    assert.deepEqual(g.crystals(...args),expected);
    assert.deepEqual(flat(g.paintPlan(...args)),flat(reference.paintPlan(...args)));
});
