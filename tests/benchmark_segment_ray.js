// SPDX-License-Identifier: MIT
// git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/SegmentGeometry.js >/tmp/segment-old.js
// node tests/benchmark_segment_ray.js /tmp/segment-old.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {load,randomCases,cornerCases}=require("./segment_ray_fixture");
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/SegmentGeometry.js"),"utf8"));
// Continue the same deterministic stream after the 120k reference cases.
const all=randomCases(a,123000);
const rows=all.slice(120000);
for(const [kind,vs] of [["corner",cornerCases(a)],["mixed",rows]]){
    function run(api){let sum=0,t=Date.now();for(let j=0;j<40;j++)for(const v of vs){
        const z=api.pullPose(...v);sum+=z.x+z.y+z.scaleX+z.scaleY;
    }return {ms:Date.now()-t,sum};}
    run(a);run(b);const pairs=[];
    for(let i=0;i<5;i++){let x,y;if(i%2){y=run(b);x=run(a);}else{x=run(a);y=run(b);}
        assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
    console.log(JSON.stringify({kind,calls:120000,pairs}));
}
