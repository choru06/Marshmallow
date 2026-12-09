// SPDX-License-Identifier: MIT
// git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/FocusGeometry.js >/tmp/focus-old.js
// node tests/benchmark_focus_rect.js /tmp/focus-old.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {load,canvas,cases}=require("./focus_rect_fixture");
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/FocusGeometry.js"),"utf8"));
function run(api,arr) {
    let sum=0,t=Date.now();
    for(let j=0;j<100;j++)for(const v of arr) {
        const result=api.visibleBounds(v,canvas,0,300);
        if(result)sum+=result.top+result.bottom;
    }
    return {ms:Date.now()-t,sum};
}
for(const [i,arr] of cases().entries()) {
    run(a,arr);run(b,arr);
    const pairs=[];
    for(let j=0;j<7;j++) {
        let x,y;
        if(j%2){y=run(b,arr);x=run(a,arr);}else{x=run(a,arr);y=run(b,arr);}
        assert.ok(Math.abs(x.sum-y.sum)<1e-5);
        pairs.push([x.ms,y.ms]);
    }
    console.log(JSON.stringify({kind:i?"rotated":"axis-aligned",calls:25600,pairs}));
}
