// SPDX-License-Identifier: MIT
// Run from a checkout with the recorded base commit available.
const fs=require("node:fs"),path=require("node:path"),{execFileSync}=require("node:child_process");
const workloads=require("./focus_geometry_fixture");
const root=path.join(__dirname,"..");
const base=process.argv[2]||"16a4d8c568bd56edc8df0052e80f53591b2b710f";
const file="companion-shell/FocusGeometry.js";
const load=s=>new Function(s.replace(/^\.pragma library\s*/m,"")+"\nreturn {visibleBounds};")();
const old=load(execFileSync("git",["show",base+":"+file],{cwd:root,encoding:"utf8"}));
const next=load(fs.readFileSync(path.join(root,file),"utf8"));
const {mixed,contained}=workloads();
let sink=0;
function run(api,rows,reps){
    const start=performance.now();
    for(let i=0;i<reps;i++)for(const f of rows){
        const value=api.visibleBounds(...f);
        if(value)sink+=value.top;
    }
    return performance.now()-start;
}
for(const [name,rows,reps] of [["contained",contained,50],["mixed",mixed.slice(0,2000),25]]){
    for(let i=0;i<3;i++){run(old,rows,reps);run(next,rows,reps);}
    const before=[],after=[];
    for(let i=0;i<15;i++){
        if(i%2){after.push(run(next,rows,reps));before.push(run(old,rows,reps));}
        else{before.push(run(old,rows,reps));after.push(run(next,rows,reps));}
    }
    before.sort((a,b)=>a-b);after.sort((a,b)=>a-b);
    console.log(JSON.stringify({name,operations:rows.length*reps,beforeP50:before[7],afterP50:after[7],beforeP95:before[14],afterP95:after[14],sink}));
}
