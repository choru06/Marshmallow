// SPDX-License-Identifier: MIT
// node tests/benchmark_search_mask.js /tmp/LauncherLogic-old.js /tmp/TasksLogic-old.js
const fs=require("node:fs"),path=require("node:path"),assert=require("node:assert/strict");
const {queries,apps,tasks,load}=require("./search_mask_fixture");
const read=name=>fs.readFileSync(path.join(__dirname,"../companion-shell",name),"utf8");
const before=load(fs.readFileSync(process.argv[2],"utf8"),fs.readFileSync(process.argv[3],"utf8"));
const after=load(read("LauncherLogic.js"),read("TasksLogic.js"));
function measureApps(api,size,rounds){
    const startBuild=Date.now(), index=api.Launcher.buildIndex(apps(size));
    const build=Date.now()-startBuild;let count=0,start=Date.now();
    for(let j=0;j<rounds;j++)for(const q of queries)count+=api.Launcher.ranked(index,q,j%3===0?"Utility":"",true).length;
    return {build,ms:Date.now()-start,count};
}
function measureTasks(api){
    const idx=api.Tasks.buildTaskSearchIndex(tasks());api.Tasks.searchIndexedTasks(idx,"q");
    let count=0,start=Date.now();
    for(let j=0;j<300;j++)for(const q of queries)count+=api.Tasks.searchIndexedTasks(idx,q).length;
    return {ms:Date.now()-start,count};
}
for(const [name,measure] of [128,256,1024].map(n=>["apps "+n,api=>measureApps(api,n,30)]).concat([["tasks 100",measureTasks]])){
    const pairs=[];
    for(let i=0;i<5;i++){
        let a,b;if(i%2){b=measure(after);a=measure(before)}else{a=measure(before);b=measure(after)}
        assert.equal(a.count,b.count);pairs.push([a,b]);
    }
    console.log(JSON.stringify({name,pairs}));
}
