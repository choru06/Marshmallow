// SPDX-License-Identifier: MIT
// git show ea85ec5a15775cec6fbdb750ffbe4d824bf0d967:companion-shell/CrystalFinish.js >/tmp/crystal-old.js
// node tests/benchmark_crystal_seeds.js /tmp/crystal-old.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {load}=require("./crystal_seed_fixture");
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/mallow-kit/CrystalFinish.js"),"utf8"));
const geom=Array.from({length:128},(_,i)=>[420+i/3,150+(i%17)/5,24,true,true]);
const mixed=Array.from({length:128},(_,i)=>[420+i/3,150+(i%17)/5,24,i%2===0,i%3===0]);
function run(api,arr,reps){let t=Date.now(),sum=0;api.paintPlans.clear();for(let j=0;j<reps;j++)for(const g of arr){
    const p=api.paintPlan(...g);sum+=p.at(0)+p.at(p.length-1)+p.length;
}return {ms:Date.now()-t,sum};}
for(const [name,arr,reps] of [["resize",geom,250],["mixed",mixed,250],["stable",geom.slice(0,8),4000]]){
    run(a,arr,reps);run(b,arr,reps);const pairs=[];
    for(let i=0;i<5;i++){let x,y;if(i%2){y=run(b,arr,reps);x=run(a,arr,reps);}else{x=run(a,arr,reps);y=run(b,arr,reps);}
        assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
    console.log(JSON.stringify({name,calls:arr.length*reps,pairs}));
}
