// SPDX-License-Identifier: MIT
// node tests/benchmark_text_mixed.js /tmp/baseline-TextTools.js
const fs = require("node:fs"), path = require("node:path"), assert = require("node:assert/strict");
const {performance} = require("node:perf_hooks");
function load(file) {
    return new Function(fs.readFileSync(file, "utf8").replace(/^\.pragma library\s*$/m, "")
        + "\nreturn {count};")();
}
if (!process.argv[2]) throw Error("provide baseline TextTools.js");
const a = load(process.argv[2]), b = load(path.join(__dirname, "../companion-shell/TextTools.js"));
let checked = 0;
function same(s) { assert.deepEqual(b.count(s), a.count(s)); checked++; }
for (let i=0;i<128;i++) for (let j=0;j<128;j++) {
    const x=String.fromCharCode(i,j); same("😀"+x); same(x+"\u0301");
}
for (let i=0xac00;i<=0xd7a3;i++) {
    const x=String.fromCharCode(i); same("ᄀ"+x+"한ᆨ"); same("😀"+x+"\r\n"+x+"A");
}
let seed=123456789;
function pick(k) { seed=(Math.imul(seed,1664525)+1013904223)>>>0; return (seed>>>8)%k; }
const alphabet=["\u0301","\u0600","ᄀ","ᅡ","ᆨ","👩🏻‍💻","🇰","🇷","\u200d","\u200c","क्","ष","\u093e","\u00a0","\u2028","\ud800","😀","a","b","가","각","한","\r","\n"," ","\t","\0","!"];
for(let i=0;i<25000;i++) {
    let s=""; for(let j=0;j<12;j++) s+=pick(4)?alphabet[pick(alphabet.length)]:String.fromCodePoint(pick(0x110000));
    same(s);
}
const workloads={mixedSparse:("한글 Blender 3D project 001\r\n".repeat(100)+"👩🏻‍💻").repeat(12),
    mixedDense:"안녕 👩🏻‍💻 café\r\n".repeat(1800),
    complex:"👩🏻‍💻🇰🇷क्ष각".repeat(1800),
    simple:"한글 Blender 3D project 001\r\n".repeat(1200)};
const quant=v=>{v.sort((x,y)=>x-y);return [.5,.95,.99].map(q=>v[Math.ceil(v.length*q)-1]);};
let sink=0;
for(const [name,s] of Object.entries(workloads)) {
    same(s);
    const run=f=>{const t=performance.now();for(let i=0;i<3;i++)sink+=f.count(s).characters;return performance.now()-t;};
    for(let i=0;i<5;i++){run(a);run(b);}
    const old=[],next=[];
    for(let i=0;i<101;i++) {
        if(i%2){next.push(run(b));old.push(run(a));}else{old.push(run(a));next.push(run(b));}
    }
    console.log(JSON.stringify({name,units:s.length,old:quant(old),next:quant(next)}));
}
console.log({checked,sink});
