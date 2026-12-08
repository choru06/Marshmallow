// SPDX-License-Identifier: MIT
// node tests/benchmark_triple_gesture.js /tmp/baseline-gesture.js
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path");
const {performance} = require("node:perf_hooks");
function load(file) {
    return new Function(fs.readFileSync(file,"utf8").replace(/^\.pragma library\s*/,"")
        +"\nreturn {pairIdle,pairUpdate,tripleUpdate};")();
}
const a=load(process.argv[2]),b=load(path.join(__dirname,"../companion-shell/gesture.js"));
let seed=0xabc123;
function rand(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)/16777216;}
const shuffle=p=>p.map(v=>({v,key:rand()})).sort((a,b)=>a.key-b.key).map(t=>t.v);
let checked=0;
for(let j=0;j<12000;j++){
    const count=j%2+2,fn=count===2?"pairUpdate":"tripleUpdate";
    const factor=[undefined,NaN,.1,.75,.8,1,1.2,1.5,2][j%9];
    const base=Array.from({length:count},(_,i)=>({id:i+50,x:30+i*40,y:80+i*2}));
    let x=a.pairIdle(),y=b.pairIdle();
    const step=p=>{p=shuffle(p);x=a[fn](x,p,factor);y=b[fn](y,p,factor);assert.deepEqual(y,x);checked++;};
    for(let n=1;n<=count;n++)step(base.slice(0,n));
    for(let k=0;k<9;k++){
        let p=base.map(t=>({id:t.id,x:t.x+(rand()-.5)*200,y:t.y+(rand()-.5)*100}));
        if(k===7)switch(j%7){
            case 0:p=p.slice(0,1);break;
            case 1:p=p.slice(0,-1);break;
            case 2:p[0].id=999;break;
            case 3:p.push({id:999,x:0,y:0});break;
            case 4:p[0].x=Infinity;break;
            case 5:p[0].id=p[1].id;break;
        }
        step(p);
    }
    step([]);step([]);
}
console.log({checked});
seed=0xabc123;
const p=Array.from({length:3},(_,i)=>({id:i,x:30+i*40,y:100+i*2}));
const moves=Array.from({length:3500},(_,i)=>shuffle(p.map(v=>({
    id:v.id,x:v.x+Math.sin(i/10)*80,y:v.y+Math.cos(i/13)*12}))));
let sink=0;
function run(g){
    let t=performance.now(),state=g.tripleUpdate(g.pairIdle(),p,1);
    for(const points of moves){state=g.tripleUpdate(state,points,1);sink+=state.progress;}
    return performance.now()-t;
}
for(let i=0;i<5;i++){run(a);run(b);}
const old=[],next=[];
for(let i=0;i<101;i++){
    if(i%2){next.push(run(b));old.push(run(a));}else{old.push(run(a));next.push(run(b));}
}
const qs=v=>{v.sort((a,b)=>a-b);return [.5,.95,.99].map(q=>v[Math.ceil(v.length*q)-1]);};
console.log({old:qs(old),next:qs(next),sink});
