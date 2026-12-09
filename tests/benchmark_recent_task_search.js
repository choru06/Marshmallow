// SPDX-License-Identifier: MIT
// node tests/benchmark_recent_task_search.js BASELINE CANDIDATE
// Both inputs must be trusted Git revisions. Uses the exact JS at each ref.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {performance} = require("node:perf_hooks");
const path = require("node:path");
const vm = require("node:vm");
const root = path.resolve(__dirname, "..");
function git(...args) { return execFileSync("git", args, {cwd:root, encoding:"utf8"}); }
function revision(value) {
    if (!value) throw Error("Provide baseline and candidate revisions");
    return git("rev-parse", "--verify", "--end-of-options", value+"^{commit}").trim();
}
function load(ref, filename) {
    const context = {};
    const source = git("show", ref+":"+filename)
        .replace(/^\.pragma library\s*$/m, "")
        .replace(/^\.import "([^"]+)" as (\w+)\s*$/gm, (_, relative, name) => {
            context[name] = load(ref, path.posix.join(path.posix.dirname(filename),relative));
            return "";
        });
    vm.createContext(context);
    vm.runInContext(source,context,{filename});
    return context;
}
const revisions = process.argv.slice(2).map(revision);
assert.equal(revisions.length,2);
assert.notEqual(...revisions);
const [oldRecent,newRecent] = revisions.map(r=>load(r,"companion-shell/RecentFileView.js"));
const [oldTasks,newTasks] = revisions.map(r=>load(r,"companion-shell/TasksLogic.js"));
const rows = Array.from({length:20},(_,i)=>({id:String(i),
    name:["file000002","ＦＩＬＥ2","Cafe\u0301","한글"][i%4]+(20-i)+".blend",
    folder:"/home/"+["Work","work","프로젝트","작업"][i%4]}));
const tasks = Array.from({length:100},(_,i)=>({id:String(i),
    text:["한글 렌더링 모델링","캐릭터 텍스처 작업","Cafe\u0301 ＦＵＬＬ","작업 확인 ㄱㄹ"][i%4]
        +" "+i+" "+"프로젝트 작업 ".repeat(10)}));
const queries=["ㅎㄱ","ㅋㄹㅌ ㅌㅅㅊ","작업 ㅎㄱ","full café","ㄱ","missing","렌더링","ㄱㄹ","프로젝트 ㅈㅇ"];
const ids=list=>Array.from(list,x=>x.id);
for(const mode of ["recent","name","folder"])
    for(const q of ["","café","file","한글","missing"])
        assert.deepEqual(ids(oldRecent.visibleRows(rows,q,"",mode,"")),ids(newRecent.visibleRows(rows,q,"",mode,"")));
let index=newTasks.buildTaskSearchIndex(tasks);
for(const q of ["",...queries])
    assert.deepEqual(ids(oldTasks.searchTasks(tasks,q)),ids(newTasks.searchIndexedTasks(index,q)));
let sink=0;
function run(fn,batch) {
    const start=performance.now();
    for(let i=0;i<batch;i++) sink+=fn(i).length;
    return performance.now()-start;
}
function summary(values) {
    const s=values.slice().sort((a,b)=>a-b);
    return Object.fromEntries([50,95,99].map(p=>["p"+p,s[Math.ceil(s.length*p/100)-1]]));
}
function compare(old,newer,batch) {
    const raw={baseline:[],candidate:[]};
    for(let i=-2;i<100;i++){
        for(const method of i%2?["candidate","baseline"]:["baseline","candidate"]){
            const elapsed=run(method==="baseline"?old:newer,batch);
            if(i>=0)raw[method].push(elapsed);
        }
    }
    return {batch,raw,baseline:summary(raw.baseline),candidate:summary(raw.candidate)};
}
const results={recent:compare(
    i=>oldRecent.visibleRows(rows,"","",i%2?"folder":"name",""),
    i=>newRecent.visibleRows(rows,"","",i%2?"folder":"name",""),200)};
for(const mode of ["fresh","reuse","session"]){
    let current=newTasks.buildTaskSearchIndex(tasks);
    results["tasks_"+mode]=compare(i=>oldTasks.searchTasks(tasks,queries[i%queries.length]),i=>{
        if(mode==="fresh"||(mode==="session"&&i%10===0))current=newTasks.buildTaskSearchIndex(tasks);
        return newTasks.searchIndexedTasks(current,queries[i%queries.length]);
    },100);
}
console.log(JSON.stringify({scope:"JS list projection, no Qt rendering or I/O",node:process.version,
    revisions,samples:100,rows:rows.length,tasks:tasks.length,results,sink},null,2));
