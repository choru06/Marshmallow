// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test");
const logic=require("./qml_js_loader.js")("TasksLogic.js");
const {items,sequences,benchmarkItems}=require("./task_refinement_fixture");
test("compiled refinements inspect only previous matching records",()=>{
    const rows=benchmarkItems(),index=logic.buildTaskSearchIndex(rows);
    logic.searchIndexedTasks(index,"");
    logic.searchIndexedTasks(index,"pro");
    assert.equal(index.records,null);
    const before=logic.searchIndexedTasks(index,"project");
    assert.equal(before.length,8);
    let visits=0;
    for(const record of index.records){
        const text=record.text,mask=record.mask;
        Object.defineProperty(record,"text",{get(){++visits;return text;}});
        Object.defineProperty(record,"mask",{get(){++visits;return mask;}});
    }
    const after=logic.searchIndexedTasks(index,"project 1");
    assert.deepEqual(Array.from(after),Array.from(logic.searchTasks(rows,"project 1")));
    assert.ok(visits<=before.length*2,"candidate reads "+visits);
});
test("fuzzy class transitions, broadening, blank queries and replacement never lose rows",()=>{
    const rows=[{text:"한글"},{text:"ㅎㄱ"},{text:"ㅎ"},{text:"한글 렌더링"},{text:"ᄒᄀ 렌더링"},null,{text:42}];
    const index=logic.buildTaskSearchIndex(rows);
    for(const q of ["ㅎ","ㅎ","ㅎㄱ","ㅎㄱ 렌","렌 ㅎㄱ","ㅎ","", "ㅎㄱ","ᄒᄀ","ㅎㄱ 렌더링","없는","없는 단어","렌더링"," "]) {
        const got=logic.searchIndexedTasks(index,q),want=logic.searchTasks(rows,q);
        assert.equal(got.length,want.length,q);
        for(let i=0;i<want.length;i++)assert.equal(got[i],want[i],q);
    }
    const old=logic.searchIndexedTasks(index,"ㅎㄱ");
    old.length=0;
    assert.ok(logic.searchIndexedTasks(index,"ㅎㄱ").length>0);
    const replacement=[{text:"다른 작업"}];
    assert.equal(logic.searchIndexedTasks(logic.buildTaskSearchIndex(replacement),"ㅎㄱ").length,0);
});
test("25k seeded sequential search edits preserve direct results and identities",()=>{
    const rows=items(),index=logic.buildTaskSearchIndex(rows);
    const terms=["","ㅎ","ㅎㄱ","ㅋㄹ","ㅋㄹㅌ","ㅌㅅ","ㅌㅅㅊ","ㄱ","ㄱㄹ","ᄏᄅᄐ","렌","렌더","렌더링","full","café","Cafe\u0301","ＦＵＬＬ","missing","프로","프로젝트","작업","10","1","💡","ᄒ","ᄒᄀ"];
    let seed=18324;
    const rnd=n=>((seed=Math.imul(seed,1664525)+1013904223>>>0)>>>8)%n;
    const check=q=>{
        const a=logic.searchTasks(rows,q),b=logic.searchIndexedTasks(index,q);
        assert.equal(a.length,b.length,q);
        for(let j=0;j<a.length;j++)assert.equal(a[j],b[j],q);
    };
    for(let i=0;i<25000;i++){
        const q=Array.from({length:1+rnd(3)},()=>terms[rnd(terms.length)]).join(" ");
        check(q);
    }
    for(const qs of Object.values(sequences))for(const q of qs)check(q);
});

test("repeated normalized terms return a fresh array without revisiting records",()=>{
    const rows=benchmarkItems(),index=logic.buildTaskSearchIndex(rows);
    logic.searchIndexedTasks(index,"project");
    const first=logic.searchIndexedTasks(index,"project");
    const expected=Array.from(first);
    first.length=0;
    for(const record of index.records){
        Object.defineProperty(record,"text",{get(){throw Error("revisited text");}});
        Object.defineProperty(record,"mask",{get(){throw Error("revisited mask");}});
    }
    assert.deepEqual(Array.from(logic.searchIndexedTasks(index,"ＰＲＯＪＥＣＴ ")),expected);
});
