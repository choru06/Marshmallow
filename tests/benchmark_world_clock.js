// SPDX-License-Identifier: MIT
// node tests/benchmark_world_clock.js /tmp/baseline-world-clock.js
const assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path");
const {performance} = require("node:perf_hooks");
function load(file) {
    return new Function(fs.readFileSync(file,"utf8").replace(/^\.pragma library\s*$/m,"")
        +"\nreturn {cities,city,offsetAt,isSummerTime,localParts,toUtc,rows,summary};")();
}
const a=load(process.argv[2]),b=load(path.join(__dirname,"../companion-shell/WorldClock.js"));
let checked=0;
function same(x,y){assert.deepEqual(x,y);checked++;}
for(let ms=Date.UTC(2024,0,1);ms<Date.UTC(2031,0,1);ms+=6*3600000)
    for(const c of a.cities){
        same(a.offsetAt(c.id,ms),b.offsetAt(c.id,ms));
        same(a.isSummerTime(c.id,ms),b.isSummerTime(c.id,ms));
    }
for(const c of a.cities)
    for(const year of [1900,1999,2000,2024,2026,2028,2030,2100,9998])
    for(const month of [3,4,9,10,11])
    for(const day of [1,2,7,8,14,21,25,28,31])
    for(const minutes of [0,60,90,119,120,150,179,180,240,1439])
        same(a.toUtc(c.id,year,month,day,minutes,false),b.toUtc(c.id,year,month,day,minutes,false));
const ids=a.cities.map(c=>c.id);
for(let i=0;i<2000;i++){
    const t=Date.UTC(2024+i%10,i%12,i%28+1,i%24,i%60);
    same(a.rows(ids,ids[i%17],t,i%2===0),b.rows(ids,ids[i%17],t,i%2===0));
}
for(const ms of [NaN,Infinity,-Infinity,-8640000000000001,8640000000000001,0,null,"1234"])
    for(const c of a.cities){
        same(a.offsetAt(c.id,ms),b.offsetAt(c.id,ms));same(a.localParts(c.id,ms),b.localParts(c.id,ms));
    }
console.log({checked});
let sink=0;
const qs=v=>{v.sort((x,y)=>x-y);return [.5,.95,.99].map(q=>v[Math.ceil(v.length*q)-1]);};
for(const n of [4,17]){
    const selected=n===4?["seoul","london","newyork","sydney"]:ids;
    const run=g=>{const start=performance.now();for(let i=0;i<150;i++)sink+=g.rows(selected,"seoul",Date.UTC(2026,5,1,0,i)).length;return performance.now()-start;};
    for(let i=0;i<5;i++){run(a);run(b);}
    const x=[],y=[];
    for(let i=0;i<101;i++){
        if(i%2){y.push(run(b));x.push(run(a));}else{x.push(run(a));y.push(run(b));}
    }
    console.log({cities:n,old:qs(x),next:qs(y),sink});
}
