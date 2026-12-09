// SPDX-License-Identifier: MIT
// Run from a checkout: node tests/benchmark_desktop_navigation_rank.js [base SHA]
const fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const {execFileSync}=require("node:child_process"), {performance}=require("node:perf_hooks");
const assert=require("node:assert/strict");
const root=path.resolve(__dirname,".."), base=process.argv[2]||"16a4d8c568bd56edc8df0052e80f53591b2b710f";
if (!/^[0-9a-f]{40}$/.test(base)) throw Error("Expected a full baseline SHA");
function load(file,baseline) {
    const relative="companion-shell/"+file;
    const context={};
    const source=(baseline?execFileSync("git",["show",base+":"+relative],{cwd:root,encoding:"utf8"})
        :fs.readFileSync(path.join(root,relative),"utf8"))
        .replace(/^\.pragma library\s*/m,"")
        .replace(/^\.import "([^"]+)" as (\w+)\s*$/gm,(_,name,ns)=>{context[ns]=load(name,baseline);return "";});
    vm.createContext(context);
    vm.runInContext(source,context,{filename:relative});
    return context;
}
const queries=["","blender krita","orgstudioapp15","ㅈㅇㅎㄱ","missing","blender krita project1 app1 org studio","workspace 3","색상","app31"];
function profiles(count,members) {
    return Array.from({length:count},(_,i)=>({name:i===0?"":"profile"+i,status:"saved",workspace:i%9+1,
        members:Array.from({length:members},(_,j)=>({appId:"org.studio.App"+j+".project"+i+".Blender.Krita.작업환경"}))}));
}
function measure(old,next) {
    const run=fn=>{let n=0;for(let i=0;i<12;i++)for(const q of queries)n+=fn(q).length;return n;};
    for(const q of queries)assert.equal(JSON.stringify(old(q)),JSON.stringify(next(q)));
    for(let i=0;i<3;i++)assert.equal(run(old),run(next));
    const samples=[[],[]];
    for(let i=0;i<15;i++)for(const k of i%2?[1,0]:[0,1]) {
        const start=performance.now();
        run(k?next:old);
        samples[k].push(performance.now()-start);
    }
    return samples.map(a=>{a.sort((x,y)=>x-y);return {p50:a[7],p95:a[14]};});
}
for(const [count,members] of [[0,0],[3,4],[17,32]]) {
    const rows=profiles(count,members);
    for(const file of ["DesktopPaletteLogic.js","DesktopNavigatorLogic.js"]) {
        const a=load(file,true), b=load(file,false);
        const call=(logic,q)=>file.includes("Palette")?logic.localRows(q,"all",rows):logic.localRows({query:q,kind:"all",page:0},rows);
        console.log(JSON.stringify({file,count,members,queries:queries.length,iterations:12,
            baselineAndCandidateMs:measure(q=>call(a,q),q=>call(b,q))}));
    }
}
