// SPDX-License-Identifier: MIT
// node tests/benchmark_launcher_rebuild.js /tmp/LauncherLogic-baseline.js
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const {performance}=require('node:perf_hooks');
const load=s=>new Function(s.replace(/^\.pragma library\s*/,'')+'\nreturn {buildIndex,createIndexBuilder:typeof createIndexBuilder==="undefined"?null:createIndexBuilder};')();
const base=load(fs.readFileSync(process.argv[2],'utf8'));
const candidate=load(fs.readFileSync(path.join(__dirname,'../companion-shell/LauncherLogic.js'),'utf8'));
const names=['Firefox','Visual Studio Code','블렌더','한글 도구','ＡＢＣ','Iİß','한','Photo editor','계산기','Krita'];
const create=n=>Array.from({length:n},(_,i)=>({
    id:'app.'+i,name:names[i%names.length]+' '+i,genericName:'그래픽 편집 tools '+i,
    keywords:['3D','프로젝트','keyword '+i],categories:['Utility',i%2?'Graphics':'Network']
}));
function percentiles(values) {
    const sorted=values.slice().sort((a,b)=>a-b);
    return Object.fromEntries([.5,.95,.99].map(q=>['p'+Math.round(q*100),sorted[Math.ceil(q*sorted.length)-1]]));
}
const results=[];
let sink=0;
for(const n of [512,1500]) {
    const entries=create(n);
    const one=entries.map((e,i)=>i===0?{...e,keywords:['different']}:{...e});
    const all=entries.map(e=>({...e,name:e.name+' changed'}));
    for(const mode of ['first-index','one-change','all-change']) {
        const input=mode==='first-index'?entries:mode==='one-change'?one:all;
        const expected=JSON.stringify(base.buildIndex(input));
        const raw={baseline:[],candidate:[]};
        for(let i=-4;i<101;i++) {
            for(const key of i%2===0?['baseline','candidate']:['candidate','baseline']) {
                // Each refresh is a single observed transition, not repeated
                // hits on an already refreshed catalog. Prime outside timing.
                const build=key==='baseline'?base.buildIndex:candidate.createIndexBuilder();
                if(mode!=='first-index') sink+=build(entries).length;
                const start=performance.now();
                const value=build(input);
                const elapsed=performance.now()-start;
                sink+=value.length;
                assert.equal(JSON.stringify(value),expected);
                if(i>=0)raw[key].push(elapsed);
            }
        }
        results.push({n,mode,raw,summary:{baseline:percentiles(raw.baseline),candidate:percentiles(raw.candidate)}});
    }
}
console.log(JSON.stringify({node:process.version,units:'ms per index rebuild',samples:101,sink,results},null,2));
