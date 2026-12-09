// SPDX-License-Identifier: MIT
// git show ea85ec5a15775cec6fbdb750ffbe4d824bf0d967:companion-shell/motion.js >/tmp/motion-old.js
// node tests/benchmark_collision_plan.js /tmp/motion-old.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {load,recipe}=require("./collision_plan_fixture");
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/motion.js"),"utf8"));
const p=recipe(a);
const args=Array.from({length:256},(_,i)=>[p,20+i/10,70,100+i*23,400,"settle",0,100]);
for(const [name,items] of [["collision-nonlinear",args],
    ["collision-linear",args.map(x=>[{...p,gestureNonlinearDamping:0},...x.slice(1)])],
    ["fallback",args.map(x=>[{...p,gestureCollision:0},...x.slice(1)])]]){
    function run(api){let t=Date.now(),sum=0;for(let j=0;j<8;j++)for(const arg of items){
        const p=api.boundedKineticPlan(...arg);sum+=p.curve[1]+p.curve[p.curve.length-1]+(p.collisions||0);
    }return {ms:Date.now()-t,sum};}
    run(a);run(b);const pairs=[];
    for(let i=0;i<5;i++){let x,y;if(i%2){y=run(b);x=run(a);}else{x=run(a);y=run(b);}
        assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
    console.log(JSON.stringify({name,calls:items.length*8,pairs}));
}
