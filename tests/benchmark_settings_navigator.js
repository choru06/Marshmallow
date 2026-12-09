// SPDX-License-Identifier: MIT
// node tests/benchmark_settings_navigator.js BASELINE CANDIDATE
// Trusted git revisions only. Compare actual production modules, including
// their imported motion and favorite-folder normalization dependencies.
const assert=require("node:assert/strict");
const {execFileSync}=require("node:child_process");
const {performance}=require("node:perf_hooks");
const path=require("node:path"), vm=require("node:vm");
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
const [oldSchema,newSchema]=revisions.map(r=>load(r,"companion-shell/SettingsSchema.js"));
const [oldNav,newNav]=revisions.map(r=>load(r,"companion-shell/DesktopNavigatorLogic.js"));
const plain=JSON.stringify;
const tasks=Array.from({length:100},(_,i)=>({id:"task-"+i,
    text:("프로젝트 렌더링 확인 Blender 3D ".repeat(8)).slice(0,160),done:i%2===0}));
const profiles=Array.from({length:17},(_,i)=>({name:i?"slot-"+i:"",status:"saved",
    workspace:i%9+1,members:Array.from({length:32},(_,j)=>({appId:
        ["org.blender.Blender","org.kde.krita","한글-작업","Café.file","app"][j%5]+"."+j,
        bounds:[0,0,100,100],allowed:true}))}));
const queries=["","프로필","작업 환경","ㅈㅇ","blender krita","blender.blender","blen","-","_","a.b",
    "café","한글","ㄱ","missing","profile 3","ㅍㄹㅍ Blender","ratio","작업 환경 profile 3 krita","b .","창 검색"];
const config=JSON.parse(plain(oldSchema.normalize({tasks})));
assert.equal(plain(oldSchema.normalize(config)),plain(newSchema.normalize(config)));
for(const query of queries){
    const spec={kind:"all",query,page:0};
    assert.equal(plain(oldNav.localRows(spec,profiles)),plain(newNav.localRows(spec,profiles)));
}
const emojiConfig={...config,tasks:tasks.map(t=>({...t,text:t.text.slice(0,140)+"👩🏻‍💻 cafe\u0301"}))};
assert.equal(plain(oldSchema.normalize(emojiConfig)),plain(newSchema.normalize(emojiConfig)));
let sink=0;
function measure(fn,batch){
    const start=performance.now();
    for(let i=0;i<batch;i++)sink+=fn(i);
    return performance.now()-start;
}
function stats(values){
    const ordered=values.slice().sort((a,b)=>a-b);
    return Object.fromEntries([50,95,99].map(p=>["p"+p,ordered[Math.ceil(values.length*p/100)-1]]));
}
function compare(old,newer,batch){
    const raw={baseline:[],candidate:[]};
    for(let i=-3;i<100;i++)for(const side of i%2?["candidate","baseline"]:["baseline","candidate"]){
        const t=measure(side==="baseline"?old:newer,batch);
        if(i>=0)raw[side].push(t);
    }
    return {batch,raw,baseline:stats(raw.baseline),candidate:stats(raw.candidate)};
}
const results={
    settings:compare(()=>oldSchema.normalize(config).tasks.length,()=>newSchema.normalize(config).tasks.length,50),
    settingsEmoji:compare(()=>oldSchema.normalize(emojiConfig).tasks.length,()=>newSchema.normalize(emojiConfig).tasks.length,50),
    navigator:compare(i=>oldNav.localRows({kind:"all",query:queries[i%queries.length],page:0},profiles).length,
        i=>newNav.localRows({kind:"all",query:queries[i%queries.length],page:0},profiles).length,100)
};
console.log(JSON.stringify({scope:"JavaScript normalization and local ranking only; no Qt rendering",
    revisions,node:process.version,samples:100,results,sink},null,2));
