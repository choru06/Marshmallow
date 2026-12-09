// SPDX-License-Identifier: MIT
// node tests/benchmark_list_dense_reorder.js /tmp/ListSync-baseline.js
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {performance}=require('node:perf_hooks');
const load=s=>new Function(s.replace(/^\.pragma library\s*/,'')+'\nreturn {keyedPatch};')();
const old=fs.readFileSync(process.argv[2],'utf8'),next=fs.readFileSync(path.join(__dirname,'../companion-shell/ListSync.js'),'utf8');
const a=load(old),b=load(next);
const forced=load(next.replace('rows.length >= 4096 && (rows.length - stationary.size >= 2048 || insertionRuns >= 2048)','rows.length - stationary.size >= 0'));
let seed=0x98765432,checked=0;
function rand(n){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)%n;}
function shuffle(a){a=a.slice();for(let i=a.length-1;i>0;i--){let j=rand(i+1);[a[i],a[j]]=[a[j],a[i]];}return a;}
function cmp(x,y,g=b){
    const p=a.keyedPatch(x,y),q=g.keyedPatch(x,y);
    assert.deepEqual(q,p);
    const rows=x.map(key=>({key})),orig=rows.slice();
    for(const s of q){
        if(s.op==='remove')rows.splice(s.index,1);
        else if(s.op==='move')rows.splice(s.to,0,rows.splice(s.from,1)[0]);
        else rows.splice(s.index,0,{key:s.key});
    }
    assert.deepEqual(rows.map(x=>x.key),Array.from(new Set(y)));
    const first=new Map();
    for(const r of orig)if(!first.has(r.key))first.set(r.key,r);
    for(const r of rows)if(first.has(r.key))assert.equal(r,first.get(r.key));
    checked++;
}
function seq(xs){return [[]].concat(xs.flatMap(k=>seq(xs.filter(x=>x!==k)).map(x=>[k,...x])));}
const small=seq(['a','b','c','한글']);
for(const x of small)for(const y of small)cmp(x,y,forced);
for(let i=0;i<1000;i++){
    let n=[512,768,1024,2048][i%4],x=Array.from({length:n},(_,i)=>String(i));
    let y=shuffle(x.filter(()=>rand(10)>1));
    for(let j=0;j<rand(100);j++)y.splice(rand(y.length+1),0,'new'+j);
    if(i%3===0){x.splice(rand(x.length),0,x[rand(x.length)]);y.push(y[0]);}
    cmp(x,y,forced);
}
seed=0x98765432;
for(let i=0;i<160;i++){
    const n=[4096,8192,5000,2048][i%4];let x=Array.from({length:n},(_,i)=>String(i));
    let y=shuffle(x.filter(()=>rand(20)>0));
    for(let j=0;j<100;j++)y.splice(rand(y.length+1),0,'new'+j);
    if(i%3===0){x.splice(rand(x.length),0,x[rand(x.length)]);y.push(y[0]);}
    cmp(x,y);
}
console.log({checked});
const qs=v=>{v.sort((a,b)=>a-b);return [.5,.95,.99].map(q=>v[Math.ceil(v.length*q)-1]);};
let sink=0;
for(const n of [1024,4096,8192]){
    const x=Array.from({length:n},(_,i)=>String(i));
    for(const mode of ['reverse','shuffle','half','sparse']){
        const y=mode==='reverse'?x.slice().reverse():mode==='shuffle'?shuffle(x):mode==='half'?x.slice(0,n/2+2).reverse().concat(x.slice(n/2+2)):x.slice(1).concat(x[0]);
        const reps=n<=1024?10:n===4096?3:1;
        const run=g=>{const t=performance.now();for(let j=0;j<reps;j++)sink+=g.keyedPatch(x,y).length;return performance.now()-t;};
        for(let j=0;j<5;j++){run(a);run(b);}
        const u=[],v=[];
        for(let j=0;j<101;j++){if(j%2){v.push(run(b));u.push(run(a));}else{u.push(run(a));v.push(run(b));}}
        console.log({n,mode,reps,old:qs(u),next:qs(v),sink});
    }
}
