// SPDX-License-Identifier: MIT
// node tests/benchmark_list_sync_ordered.js /tmp/ListSync-old.js
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {performance} = require('node:perf_hooks');
function load(file) {
    return new Function(fs.readFileSync(file,'utf8').replace(/^\.pragma library\s*/, '')+'\nreturn keyedPatch;')();
}
const base=load(process.argv[2]), next=load(path.join(__dirname,'../companion-shell/ListSync.js'));
const keys=Array.from({length:1024},(_,i)=>String(i)), large=Array.from({length:5000},(_,i)=>String(i));
const cases=[
    ['unchanged-1024',keys,keys,128],
    ['ordered-insert-delete-1024',keys,keys.flatMap((k,i)=>i%8===0?['new'+i]:[k]),64],
    ['ordered-interleaved-5000',large,large.flatMap((k,i)=>i%2===0?[k,'new'+i]:[]),8],
    ['reversed-5000',large,large.slice().reverse(),4]
];
function quantiles(raw) {
    const sorted=raw.slice().sort((a,b)=>a-b);
    return Object.fromEntries([.5,.95,.99].map(q=>['p'+Math.round(q*100),sorted[Math.ceil(q*sorted.length)-1]]));
}
const results=[];
for(const [name,a,b,batch] of cases) {
    const expected=JSON.stringify(base(a,b)), raw={baseline:[],candidate:[]};
    for(let i=-5;i<101;i++) {
        for(const label of i%2===0?['baseline','candidate']:['candidate','baseline']) {
            const fn=label==='baseline'?base:next;
            const start=performance.now();
            let value;
            for(let j=0;j<batch;j++) value=fn(a,b);
            const elapsed=performance.now()-start;
            assert.equal(JSON.stringify(value),expected);
            if(i>=0) raw[label].push(elapsed);
        }
    }
    results.push({name,batch,raw,summary:Object.fromEntries(Object.entries(raw).map(([key,value])=>[key,quantiles(value)]))});
}
console.log(JSON.stringify({node:process.version,units:'ms per batch',samples:101,results},null,2));
