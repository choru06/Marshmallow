// SPDX-License-Identifier: MIT
// git show da4bce187ead90236a5bd12cf4e152bbd63aafb8:companion-shell/motion.js >/tmp/motion-old.js
// node tests/benchmark_kinetic_knots.js /tmp/motion-old.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {load,random,args}=require("./kinetic_knots_fixture");
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/motion.js"),"utf8"));
const rnd=random();
for(let i=0;i<25000;i++)args(rnd);
const input=Array.from({length:2000},()=>args(rnd));
function run(api){let t=Date.now(),sum=0;for(let i=0;i<30;i++)for(const p of input){
    const v=api.kineticCurve(...p);sum+=v[1]+v[71]+v[v.length-1];
}return {ms:Date.now()-t,sum};}
run(a);run(b);const pairs=[];
for(let i=0;i<5;i++){let x,y;if(i%2){y=run(b);x=run(a);}else{x=run(a);y=run(b);}
    assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
console.log(JSON.stringify({calls:60000,pairs}));
