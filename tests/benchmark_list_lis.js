// SPDX-License-Identifier: MIT
// git show HEAD:companion-shell/ListSync.js | node tests/benchmark_list_lis.js -
// A baseline source file can also be supplied instead of '-'. No files are written.
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {load,random,cases}=require("./list_lis_fixture");
const a=load(fs.readFileSync(process.argv[2]==="-"?0:process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/ListSync.js"),"utf8"));
const rows=Array.from({length:8000},(_,i)=>"k"+i),near=rows.slice(),mid=rows.slice(0,512);
[near[3999],near[4000]]=[near[4000],near[3999]];
const stream=random();
for(const _ of cases(stream)) {} // Advance to the original benchmark shuffle seed.
const {shuffle}=stream;
const groups=[["near",rows,near,65],["dense",rows,shuffle(rows),22],["small",mid,shuffle(mid),500],["unchanged",rows,rows,100]];
for(const [name,x,y,reps] of groups){
    assert.deepEqual(a.keyedPatch(x,y),b.keyedPatch(x,y));
    function run(api){let sum=0,t=Date.now();for(let j=0;j<reps;j++)sum+=api.keyedPatch(x,y).length;return {ms:Date.now()-t,sum};}
    run(a);run(b);const pairs=[];
    for(let i=0;i<5;i++){let x,y;if(i%2){y=run(b);x=run(a);}else{x=run(a);y=run(b);}
        assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
    console.log(JSON.stringify({name,reps,pairs}));
}
