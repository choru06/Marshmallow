// SPDX-License-Identifier: MIT
// node tests/benchmark_contrast_search.js /tmp/ToolMath-baseline.js
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {performance}=require('node:perf_hooks');
const load=file=>new Function(fs.readFileSync(file,'utf8').replace(/^\.pragma library\s*$/m,'')+'\nreturn {suggestContrast,contrast,color};')();
const a=load(process.argv[2]),b=load(path.join(__dirname,'../companion-shell/ToolMath.js'));
let seed=717;
const rand=n=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)%n;};
const hex=n=>'#'+n.toString(16).padStart(6,'0');
const cases=[];
for(let i=0;i<20000;i++){
    const f=rand(1<<24),bg=i%2?f:rand(1<<24);
    cases.push([hex(f),hex(bg),i%3===0?undefined:i%3===1?rand(101):rand(10001)/100]);
}
for(let f=0;f<256;f++)for(const bg of [0,64,128,192,255])for(const alpha of [0,25,50,75,100])
    cases.push([hex(f*65793),hex(bg*65793),alpha]);
for(const f of ['#123','#bad','#1234567',null,{},'#fff'])for(const bg of ['#aaa','#000','bad!',null])
    for(const alpha of [undefined,0,100,'５０','bad',-1,101])cases.push([f,bg,alpha]);
for(const args of cases) assert.deepEqual(b.suggestContrast(...args),a.suggestContrast(...args));
console.log({parity:cases.length});
let sink=0;
const q=v=>{v.sort((a,b)=>a-b);return [.5,.95,.99].map(p=>v[Math.ceil(p*v.length)-1]);};
for(const [name,work] of [
    ['correction',Array.from({length:100},(_,i)=>[hex((80+i)*65793),hex((100+i)*65793),100])],
    ['mixed',cases.slice(0,150)],
    ['already-pass',Array.from({length:100},(_,i)=>[hex(i),'#ffffff',100])]]){
    const run=g=>{const start=performance.now();for(let j=0;j<4;j++)for(const args of work)sink+=Number(g.suggestContrast(...args).ok);return performance.now()-start;};
    for(let i=0;i<5;i++){run(a);run(b);}
    const x=[],y=[];
    for(let i=0;i<101;i++){if(i%2){y.push(run(b));x.push(run(a));}else{x.push(run(a));y.push(run(b));}}
    console.log({name,batch:work.length*4,old:q(x),new:q(y),sink});
}
