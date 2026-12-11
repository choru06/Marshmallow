// Compare current QML search with an exact Git baseline (requires that commit).
// node apps/native/tests/benchmark_archive_refinement.js [base-ref]
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {performance}=require('node:perf_hooks');
const baseRef=process.argv[2]||'e60c94c1b8360dc230b7b76b3038a2bd58fc63e9';
function load(q) {
    return new Function(q.slice(q.indexOf('    function sortRows'),q.indexOf('    function bytes'))
        +';return {sortRows,filterRows,searchIndex}')();
}
const base=load(execFileSync('git',['show',baseRef+':apps/native/qml/ArchiveManager.qml'],
    {cwd:path.resolve(__dirname,'../../..'),encoding:'utf8'}));
const candidate=load(fs.readFileSync(path.join(__dirname,'../qml/ArchiveManager.qml'),'utf8'));
const rows=Array.from({length:5000},(_,i)=>({
    name:['작업/Scene','Textures/Café','notes/Å','Assets/','misc/data'][i%5]+String((i*1637)%5000),
    directory:i%5===3,size:(i*7919)%400,packed:(i*1171)%100}));
const sorted=base.sortRows(rows,'name');
const scenarios={
    narrow:['t','te','tex','text','textu','textur','texture','textures','textures/','textures/c','textures/ca','textures/caf','textures/café','textures/café1','textures/café12','textures/café123'],
    mixed:['','a','as','ass','asse','asset','assets','Textures','작업','café','no match','caf','café 1','1 café','"café1"','café',''],
    broad:['a','as','a','e','s','o','a','t','r','s','1','2','3','4','5'],
    toggles:Array(8).fill('textures')
};
for(const [label,qs] of Object.entries(scenarios)){
    const indices=[base.searchIndex(sorted),candidate.searchIndex(sorted)];
    for(let i=0;i<qs.length;i++)assert.deepEqual(candidate.filterRows(sorted,qs[i],i%2===1,indices[1]),
        base.filterRows(sorted,qs[i],i%2===1,indices[0]));
    const times=[[],[]];
    for(let warm=0;warm<100;warm++)for(let j=0;j<2;j++)for(let i=0;i<qs.length;i++)
        [base,candidate][j].filterRows(sorted,qs[i],label==='toggles'?i%2===1:false,indices[j]);
    for(let run=0;run<31;run++)for(const j of run%2?[1,0]:[0,1]){
        const f=[base,candidate][j],index=indices[j],start=performance.now();
        for(let n=0;n<100;n++)for(let i=0;i<qs.length;i++)
            f.filterRows(sorted,qs[i],label==='toggles'?i%2===1:false,index);
        times[j].push((performance.now()-start)/(100*qs.length));
    }
    const med=times.map(x=>x.sort((a,b)=>a-b)[15]);
    console.log(label,'base/current median ms/query',med.map(x=>x.toFixed(5)),
        ((1-med[1]/med[0])*100).toFixed(1)+'% reduction');
}
