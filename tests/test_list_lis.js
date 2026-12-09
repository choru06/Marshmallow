// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {load,cases}=require("./list_lis_fixture");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ListSync.js"),"utf8");
const api=load(source);
// Original LIS block from da4bce187ead90236a5bd12cf4e152bbd63aafb8. Other planner phases are unchanged.
const start=source.indexOf("    const tails ="),end=source.indexOf("    const stationary",start);
const reference=load(source.slice(0,start)+"    const tails = [];\n    const previous = [];\n    for (let index = 0; index < wanted.length; ++index) {\n        if (!positions.has(wanted[index])) continue;\n        const position = positions.get(wanted[index]);\n        let low = 0;\n        let high = tails.length;\n        while (low < high) {\n            const mid = Math.floor((low + high) / 2);\n            if (positions.get(wanted[tails[mid]]) < position) low = mid + 1;\n            else high = mid;\n        }\n        previous[index] = low > 0 ? tails[low - 1] : -1;\n        tails[low] = index;\n    }\n"+source.slice(end));
test("LIS monotone tail avoids repeated map lookups",()=>{
    let reads=0;
    class CountingMap extends Map {get(key){++reads;return super.get(key);}}
    const a=Array.from({length:8000},(_,i)=>"k"+i),b=a.slice();
    [b[3999],b[4000]]=[b[4000],b[3999]];
    const result=load(source,CountingMap).keyedPatch(a,b);
    assert.equal(result.length,1);
    assert.ok(reads<=24000,"map reads: "+reads);
});
test("small and dense edit steps match original lower-bound LIS exactly",()=>{
    let n=0;
    for(const [a,b] of cases()){
        assert.deepEqual(api.keyedPatch(a,b),reference.keyedPatch(a,b));
        n++;
    }
    assert.equal(n,15020);
});
test("non-string and identity keys preserve existing planner steps",()=>{
    const o={},p={},s=Symbol("key");
    for(const [a,b] of [[[1,2,3],[3,2,1]],[[o,p,s],[p,s,o]],[[undefined,0,"0",null],[null,undefined,0]],[[1,1,2,3],[2,1,3,1]]])
        assert.deepEqual(api.keyedPatch(a,b),reference.keyedPatch(a,b));
});
