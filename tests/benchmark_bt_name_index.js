// SPDX-License-Identifier: MIT
// node tests/benchmark_bt_name_index.js /tmp/StandaloneLogic-baseline.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {performance}=require("node:perf_hooks");
const load=file=>new Function(fs.readFileSync(file,"utf8").replace(/^\.pragma library\s*$/m,"")
    +"\nreturn {btPairedDuplicateName,btPairedNameIndex: typeof btPairedNameIndex==='function'?btPairedNameIndex:null};")();
const a=load(process.argv[2]),b=load(path.join(__dirname,"../companion-shell/standalone/StandaloneLogic.js"));
let checked=0,seed=0x12345678;
const rand=k=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)%k;};
const names=[""," ","  Headset","Ｈｅａｄｓｅｔ","headset","한글","한글".normalize("NFD"),"A","a"," Café","Cafe\u0301","__proto__","constructor",null,1];
const address=i=>[0,17,34,51,(i>>8)&255,i&255].map(x=>x.toString(16).padStart(2,"0")).join(":");
for(let i=0;i<6000;i++){
    const rows=Array.from({length:rand(40)},()=>rand(9)===0?null:{name:names[rand(names.length)],address:rand(7)===0?null:rand(2)?address(rand(20)):address(rand(20)).toUpperCase()});
    const index=b.btPairedNameIndex(rows);
    for(const row of rows.concat([{name:names[rand(names.length)],address:address(rand(30))},null])){
        assert.equal(a.btPairedDuplicateName(rows,row),b.btPairedDuplicateName(rows,row,index));checked++;
    }
}
for(const rows of [null,undefined,{},[]])for(const row of [null,{name:"A",address:"00"}]){
    assert.equal(a.btPairedDuplicateName(rows,row),b.btPairedDuplicateName(rows,row,b.btPairedNameIndex(rows)));checked++;
}
console.log({checked});
const quant=v=>{v.sort((x,y)=>x-y);return [.5,.95,.99].map(q=>v[Math.ceil(v.length*q)-1]);};
let sink=0;
for(const n of [4,16,64,256])for(const mode of ["unique","mixed"]){
    const rows=Array.from({length:n},(_,i)=>({address:address(i),name:mode==="unique"?"기기 "+i:i%4===0?"Ｈｅａｄｓｅｔ":"기기 "+i,connected:i%2===0}));
    const repeat=n===4?500:n===16?100:n===64?15:2;
    const run=(g,idx)=>{const t=performance.now();for(let k=0;k<repeat;k++){
        const index=idx?g.btPairedNameIndex(rows):null;
        for(const row of rows)sink+=Number(g.btPairedDuplicateName(rows,row,index));
    }return performance.now()-t;};
    for(let i=0;i<5;i++){run(a,false);run(b,true);}
    const x=[],y=[];
    for(let i=0;i<101;i++){if(i%2){y.push(run(b,true));x.push(run(a,false));}else{x.push(run(a,false));y.push(run(b,true));}}
    console.log({n,mode,repeat,old:quant(x),next:quant(y),sink});
}
