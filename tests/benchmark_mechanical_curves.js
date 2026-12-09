// SPDX-License-Identifier: MIT
// node tests/benchmark_mechanical_curves.js /tmp/motion-old.js
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {performance}=require('node:perf_hooks');
function load(file) {
    return new Function(fs.readFileSync(file,'utf8').replace(/^\.pragma library\s*/, '')+'\nreturn mechanicalCurve;')();
}
const base=load(process.argv[2]), next=load(path.join(__dirname,'../companion-shell/motion.js'));
const args=[0,.7,1,1,.65,1,.5];
const cases=[
    ['same-nonlinear',Array.from({length:128},()=>args)],
    ['eight-recurring',Array.from({length:128},(_,i)=>[i%8/4,.7,1,1,.65,1,.5])],
    ['unique-nonlinear',Array.from({length:128},(_,i)=>[i/128,.7,1,1,.65,1,.5])],
    ['analytic',Array.from({length:256},(_,i)=>[i/128,.7,1,1,[.65,1,1.3][i%3],1,0])]
];
function quantiles(raw) {
    const sorted=raw.slice().sort((a,b)=>a-b);
    return Object.fromEntries([.5,.95,.99].map(q=>['p'+Math.round(q*100),sorted[Math.ceil(q*sorted.length)-1]]));
}
let seed=123456;
const random=()=>((seed=Math.imul(seed,1664525)+1013904223|0)>>>0)/2**32;
for(let i=0;i<5000;i++) {
    const a=[random()*20-10,random()*4,random()*3,random()*3,i%4===0?1:random()*2,random()*3,i%2?random():0];
    assert.deepEqual(next(...a),base(...a));
    assert.deepEqual(next(...a),base(...a));
}
for(const value of [undefined,null,NaN,Infinity,-Infinity,-0,0,1,-1])for(let i=0;i<7;i++) {
    const a=args.slice();a[i]=value;
    assert.deepEqual(next(...a),base(...a));
}
const results=[];
for(const [name,rows] of cases) {
    const expected=rows.map(a=>base(...a)),raw={baseline:[],candidate:[]};
    for(let i=-5;i<101;i++)for(const label of i%2===0?['baseline','candidate']:['candidate','baseline']) {
        const fn=label==='baseline'?base:next, start=performance.now();
        const output=rows.map(a=>fn(...a));
        const elapsed=performance.now()-start;
        assert.deepEqual(output,expected);
        if(i>=0)raw[label].push(elapsed);
    }
    results.push({name,calls:rows.length,raw,summary:Object.fromEntries(Object.entries(raw).map(([k,v])=>[k,quantiles(v)]))});
}
console.log(JSON.stringify({node:process.version,units:'ms per batch',samples:101,results},null,2));
