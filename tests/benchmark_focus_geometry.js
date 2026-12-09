// SPDX-License-Identifier: MIT
// Run from a checkout with the recorded base commit available.
const fs=require("node:fs"),path=require("node:path"),{execFileSync}=require("node:child_process");
const workloads=require("./focus_geometry_fixture");
const root=path.join(__dirname,"..");
const base=process.argv[2]||"da4bce187ead90236a5bd12cf4e152bbd63aafb8";
const file="companion-shell/FocusGeometry.js";
const load=s=>new Function(s.replace(/^\.pragma library\s*/m,"")+"\nreturn {visibleBounds,editBounds};")();
const old=load(execFileSync("git",["show",base+":"+file],{cwd:root,encoding:"utf8"}));
const next=load(fs.readFileSync(path.join(root,file),"utf8"));
const {mixed,contained,direct,caret}=workloads();
let sink=0;
function run(api,rows,reps,name){
    const start=performance.now();
    for(let i=0;i<reps;i++)for(const f of rows){
        const value=name==="caret"?api.editBounds(...f):api.visibleBounds(...f);
        if(value)sink+=value.top;
    }
    return performance.now()-start;
}
for(const [name,rows,reps] of [["direct",direct,50],["contained",contained,50],["mixed",mixed.slice(0,2000),25],["caret",caret.slice(0,1000),50]]){
    for(let i=0;i<3;i++){run(old,rows,reps,name);run(next,rows,reps,name);}
    const before=[],after=[];
    for(let i=0;i<15;i++){
        if(i%2){after.push(run(next,rows,reps,name));before.push(run(old,rows,reps,name));}
        else{before.push(run(old,rows,reps,name));after.push(run(next,rows,reps,name));}
    }
    before.sort((a,b)=>a-b);after.sort((a,b)=>a-b);
    console.log(JSON.stringify({name,operations:rows.length*reps,beforeP50:before[7],afterP50:after[7],beforeP95:before[14],afterP95:after[14],sink}));
}
