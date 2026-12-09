// SPDX-License-Identifier: MIT
// node tests/benchmark_launcher_prefix.js /path/to/baseline-LauncherLogic.js
const fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
const {performance}=require('node:perf_hooks');
const assert=require('node:assert/strict');
if (!process.argv[2]) throw Error('Supply baseline LauncherLogic.js');
function load(file) {
    const context=vm.createContext({});
    vm.runInContext(fs.readFileSync(file,'utf8').replace(/^\.pragma library\s*/,''),context);
    return context;
}
const logic=[load(process.argv[2]),load(path.join(__dirname,'../companion-shell/LauncherLogic.js'))];
const apps=Array.from({length:5000},(_,i)=>({id:'app'+i+'.desktop',
    name:i%37===0?'Blender Render Asset '+i:i%9===0?'작업 모델링 '+i:
        'Utility '+i+' '+['Photo','Editor','System','Music','Archive','Camera','Browser'][i%7],
    genericName:i%13===0?'blender':'tool',keywords:[i%17===0?'render':'application'],
    categories:[i%2?'Graphics':'Utility']}));
apps.push({id:'firefox.desktop',name:'Firefox',categories:['Utility']},{id:'korean.desktop',name:'시스템 설정'},
    {id:'code',name:'Visual Studio Code'},{id:'compact',name:'BlenderRender'},{id:'missingname'});
const indices=logic.map(l=>l.buildIndex(apps));
const sequences={selective:['b','bl','ble','blen','blend','blende','blender'],
    broad:['u','ut','uti','util','utili','utilit','utility'],
    miss:['x','xz','xzz','xzzz','xzzzz','xzzzzz','xzzzzzz']};
for (const [label,queries] of Object.entries(sequences)) {
    const digest=(l,i)=>{const rank=l.createRanker(i);return JSON.stringify(queries.map(q=>rank(q,'').map(x=>[x.entry.id,x.tier])));};
    assert.equal(digest(logic[0],indices[0]),digest(logic[1],indices[1]));
    const times=[[],[]];
    for(let round=0;round<8;round++) for(const mode of round%2?[1,0]:[0,1]) {
        let count=0;
        const start=performance.now();
        for(let i=0;i<25;i++) {const rank=logic[mode].createRanker(indices[mode]);for(const q of queries)count+=rank(q,'').length;}
        const elapsed=performance.now()-start;
        if(round) times[mode].push(elapsed);
        if(count<0) throw Error('count');
    }
    console.log(label,JSON.stringify({samples_ms:times,median_ms:times.map(v=>v.slice().sort((a,b)=>a-b)[3])}));
}
