// node apps/native/tests/benchmark_music_refinement.js <baseline-ref>
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
if(process.argv.length!==3)throw Error('Pass the baseline git ref');
const load=qml=>new Function(qml.slice(qml.indexOf('    function filterTracks'),qml.indexOf('    function clearFilters'))+';return filterTracks')();
const funcs=[load(execFileSync('git',['show',process.argv[2]+':apps/native/qml/Music.qml'],{encoding:'utf8'})),
    load(fs.readFileSync(path.join(__dirname,'../qml/Music.qml'),'utf8'))];
const tracks=Array.from({length:1000},(_,i)=>({id:String(i),title:['가나다 Café','Marshmallow','Track','한글'][i%4]+i,
    artist:['Artist A','아티스트 B',''][i%3],album:['Album','앨범',''][i%3]}));
const indexes=funcs.map(()=>({tracks,keys:[]}));
let n=0;
for(const a of ['','Artist A','아티스트 B','missing'])for(const b of ['','Album','앨범','missing'])
    for(const q of ['','a','CAFÉ','cafe\u0301','한글','한글','Track','missing','marsh','artist']){
        assert.deepEqual(funcs[0](indexes[0],a,b,q),funcs[1](indexes[1],a,b,q));n++;
    }
console.log(n,'equivalent existing single-term/blank queries');
for(const [label,queries,a,b] of [
    ['incremental selective',['m','ma','mar','mars','marsh','marshm','marshma','marshmal','marshmall','marshmallow'],'',''],
    ['incremental no match',['unlikely','unlikely1','unlikely12','unlikely123','unlikely1234','unlikely12345'],'',''],
    ['mixed',['a','ar','art','arti','artist','한','한글','cafe\u0301','mar','mallow','missing'],'',''],
    ['filtered',['a','ar','art','arti','artist','한','한글','cafe\u0301','mar','mallow','missing'],'Artist A','Album'],
    ['unfiltered',[''],'','']]) {
    const timings=[[],[]];
    for(let trial=0;trial<106;trial++)for(const side of trial%2?[1,0]:[0,1]){
        const t=process.hrtime.bigint();
        for(let rep=0;rep<20;rep++)for(const q of queries)funcs[side](indexes[side],a,b,q);
        if(trial>=5)timings[side].push(Number(process.hrtime.bigint()-t)/1e6/20);
    }
    console.log(label,'p50/p95 ms/session:',timings.map(x=>{x.sort((a,b)=>a-b);return [x[50].toFixed(4),x[95].toFixed(4)]}));
}
