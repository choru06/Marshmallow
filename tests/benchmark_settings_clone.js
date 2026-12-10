// SPDX-License-Identifier: MIT
// node tests/benchmark_settings_clone.js BASELINE CANDIDATE
// Compare exact trusted revisions, including dependencies. No disk/GUI timing.
const assert=require("node:assert/strict");
const {execFileSync}=require("node:child_process");
const {performance}=require("node:perf_hooks");
const path=require("node:path"),vm=require("node:vm");
const root=path.resolve(__dirname,"..");
const git=(...args)=>execFileSync("git",args,{cwd:root,encoding:"utf8"});
function load(ref,file){
    const context={};
    const source=git("show",ref+":"+file)
        .replace(/^\.pragma library\s*$/m,"")
        .replace(/^\.import "([^"]+)" as (\w+)\s*$/gm,(_,relative,name)=>{
            context[name]=load(ref,path.posix.join(path.posix.dirname(file),relative));
            return "";
        });
    vm.createContext(context);
    vm.runInContext(source,context,{filename:file});
    return context;
}
const args=process.argv.slice(2);
assert.equal(args.length,2);
const revisions=args.map(value=>git("rev-parse","--verify","--end-of-options",value+"^{commit}").trim());
assert.notEqual(...revisions);
const [old,next]=revisions.map(r=>load(r,"companion-shell/SettingsSchema.js"));
const results={};
let sink=0;
function measure(fn,batch){
    const start=performance.now();
    for(let i=0;i<batch;i++)sink+=fn().tasks.length;
    return performance.now()-start;
}
function stats(values){
    const sorted=values.slice().sort((a,b)=>a-b);
    return Object.fromEntries([50,95,99].map(p=>["p"+p,sorted[Math.ceil(sorted.length*p/100)-1]]));
}
function compare(before,after,batch){
    const raw={baseline:[],candidate:[]};
    for(let i=-3;i<101;i++)for(const side of i%2?["candidate","baseline"]:["baseline","candidate"]){
        const t=measure(side==="baseline"?before:after,batch);
        if(i>=0)raw[side].push(t);
    }
    return {batch,raw,baseline:stats(raw.baseline),candidate:stats(raw.candidate)};
}
for (const size of [0, 100]) {
    const data = JSON.parse(JSON.stringify(old.normalize({
        tasks: Array.from({length: size}, (_, i) => ({id:"task-"+i,text:"한글 렌더링 작업 "+i,done:false})),
        customProfiles: Array.from({length:8}, (_,i) => ({name:"profile"+i,settings:{flavour:"Mint",motionOverrides:{curveX1:0.2,curveX2:0.3}}}))
    })));
    assert.equal(data.customProfiles.length, 8);
    for (const mode of ["clone", "copyOptions", "edit"]) {
        const fn = schema => () => {
            if (mode !== "edit") return schema[mode](data);
            const patch = schema.copyOptions(data);
            patch.opacityPercent = 90;
            return schema.normalize(patch);
        };
        const a = fn(old), b = fn(next);
        assert.equal(JSON.stringify(a()), JSON.stringify(b()));
        assert.equal(next.copyOptions(data).tasks, data.tasks);
        results[mode+"_"+size] = compare(a,b,mode==="edit"?20:100);
    }
}
console.log(JSON.stringify({revisions,node:process.version,samples:101,scope:"settings clone/copy and edit preparation; milliseconds per batch",results,sink},null,2));
