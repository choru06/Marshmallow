// SPDX-License-Identifier: MIT
// git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/CivilDate.js >/tmp/civil-old.js
// node tests/benchmark_civil_conversion.js /tmp/civil-old.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
function load(file) {
    return new Function(fs.readFileSync(file,"utf8").replace(/^\.pragma library\s*/m,"")
        +"\nreturn {dayNumber,fromDayNumber};")();
}
const before=load(process.argv[2]),after=load(path.join(__dirname,"../companion-shell/CivilDate.js"));
const sample=Array.from({length:4000},(_,i)=>-719162+((i*7919)%3652059));
function run(api) {
    let sum=0,t=Date.now();
    for(let j=0;j<40;++j)for(const n of sample) {
        const v=api.fromDayNumber(n);
        sum+=api.dayNumber(v)+v.day;
    }
    return {ms:Date.now()-t,sum};
}
run(before);run(after);
const pairs=[];
for(let i=0;i<7;++i) {
    let a,b;
    if(i%2){b=run(after);a=run(before);}else{a=run(before);b=run(after);}
    assert.equal(a.sum,b.sum);
    pairs.push([a.ms,b.ms]);
}
console.log(JSON.stringify({roundTrips:160000,pairs}));
