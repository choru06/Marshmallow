// SPDX-License-Identifier: MIT
// node tests/benchmark_text_properties.js /path/to/baseline-TextTools.js
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const assert=require('node:assert/strict'),{performance}=require('node:perf_hooks');
if(!process.argv[2])throw Error('supply baseline TextTools.js');
function load(file){const c=vm.createContext({});vm.runInContext(fs.readFileSync(file,'utf8').replace(/^\.pragma library\s*/,''),c);return c;}
const engines=[load(process.argv[2]),load(path.join(__dirname,'../companion-shell/TextTools.js'))];
const cases={ascii:"let value = 42;\r\n".repeat(6000),mixed:"안녕 👩🏻‍💻 café\r\n".repeat(6000),
    jamo:"한글 ".repeat(12000),indic:"क्‍ष नमस्ते বাংলা ".repeat(5000),
    cjk:"日本語中文漢字かな 카메라 한글 ".repeat(5000),
    diverse:Array.from({length:50000},(_,i)=>String.fromCodePoint(0x80+(i*37)%0x10ff00)).join("")};
for(const [name,value] of Object.entries(cases)){
    assert.equal(JSON.stringify(engines[0].count(value)),JSON.stringify(engines[1].count(value)));
    const samples=[[],[]];
    for(let round=0;round<6;round++)for(const mode of round%2?[1,0]:[0,1]){
        const start=performance.now();
        for(let j=0;j<3;j++)engines[mode].count(value);
        if(round)samples[mode].push(performance.now()-start);
    }
    console.log(name,JSON.stringify({samples,median:samples.map(s=>s.slice().sort((a,b)=>a-b)[2])}));
}
