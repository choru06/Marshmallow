// SPDX-License-Identifier: MIT
// node tests/benchmark_task_refinement.js /tmp/tasks-baseline.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const launcher=require("./qml_js_loader.js")("LauncherLogic.js");
const {benchmarkItems,sequences}=require("./task_refinement_fixture");
function load(source){return new Function("Launcher",source.replace(/^\.pragma library\s*/m,"").replace(/^\.import .*$/gm,"")
    +"\nreturn {buildTaskSearchIndex,searchIndexedTasks};")(launcher);}
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/TasksLogic.js"),"utf8"));
const rows=benchmarkItems();
for(const [name,queries] of Object.entries(sequences)){
    const ai=a.buildTaskSearchIndex(rows),bi=b.buildTaskSearchIndex(rows);
    for(const q of queries)assert.deepEqual(a.searchIndexedTasks(ai,q),b.searchIndexedTasks(bi,q));
    function run(api,reps=700){
        const index=api.buildTaskSearchIndex(rows);let sum=0,t=Date.now();
        for(let i=0;i<reps;i++)for(const q of queries)sum+=api.searchIndexedTasks(index,q).length;
        return {ms:Date.now()-t,sum};
    }
    run(a,100);run(b,100);const pairs=[];
    for(let k=0;k<5;k++){let x,y;if(k%2){y=run(b);x=run(a);}else{x=run(a);y=run(b);}
        assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
    console.log(JSON.stringify({name,calls:700*queries.length,pairs}));
}
