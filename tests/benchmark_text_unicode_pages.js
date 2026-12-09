// SPDX-License-Identifier: MIT
// node tests/benchmark_text_unicode_pages.js /tmp/TextTools-old.js
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {performance}=require('node:perf_hooks');
function compile(file) {
    return new Function(fs.readFileSync(file,'utf8').replace(/^\.pragma library\s*/, '')+'\nreturn scan;');
}
const factories={baseline:compile(process.argv[2]),candidate:compile(path.join(__dirname,'../companion-shell/TextTools.js'))};
const mixed='漢字 ภาษาไทย हिंदी 👩🏻‍💻 한 é '.repeat(500);
const cases=[
    ['ascii-hangul','한글 ascii project\r\n'.repeat(1000),8,false],
    ['mixed',mixed,1,false],
    ['emoji','👨‍👩‍👧‍👦🇰🇷🏳️‍🌈👍🏽'.repeat(700),1,false],
    ['diverse',Array.from({length:10000},(_,i)=>String.fromCodePoint(0x1000+(i*37)%0x100000)).join(''),1,false],
    ['short-complex','👩🏻‍💻 한글 café',512,false],
    ['first-complex',mixed,1,true]
];
function quantiles(raw) {
    const sorted=raw.slice().sort((a,b)=>a-b);
    return Object.fromEntries([.5,.95,.99].map(q=>['p'+Math.round(q*100),sorted[Math.ceil(q*sorted.length)-1]]));
}
const results=[];
for(const [name,value,batch,fresh] of cases) {
    const expected=JSON.stringify(factories.baseline()(value)), raw={baseline:[],candidate:[]};
    const warm={baseline:factories.baseline(),candidate:factories.candidate()};
    warm.baseline(mixed);warm.candidate(mixed);
    for(let i=-5;i<101;i++)for(const label of i%2===0?['baseline','candidate']:['candidate','baseline']) {
        const fn=fresh?factories[label]():warm[label];
        const start=performance.now();
        let result;
        for(let j=0;j<batch;j++)result=fn(value);
        const elapsed=performance.now()-start;
        assert.equal(JSON.stringify(result),expected);
        if(i>=0)raw[label].push(elapsed);
    }
    results.push({name,length:value.length,batch,fresh,raw,summary:Object.fromEntries(Object.entries(raw).map(([key,v])=>[key,quantiles(v)]))});
}
console.log(JSON.stringify({node:process.version,units:'ms per batch',samples:101,results},null,2));
