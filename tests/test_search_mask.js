// SPDX-License-Identifier: MIT
const test=require("node:test"), assert=require("node:assert/strict"), fs=require("node:fs"), path=require("node:path");
const {queries,apps,tasks,load}=require("./search_mask_fixture");
const read=name=>fs.readFileSync(path.join(__dirname,"../companion-shell",name),"utf8");
const {Launcher:L,Tasks:T}=load(read("LauncherLogic.js"),read("TasksLogic.js"));
test("ASCII letter mask is a necessary condition, not a matching score",()=>{
    assert.equal(typeof L.searchLetterMask,"function");
    assert.equal(L.searchLetterMask("한글😀"),0);
    assert.equal(L.searchLetterMask("aaz"),(1<<0)|(1<<25));
    const large=L.buildIndex(apps(256)),small=L.buildIndex(apps(128));
    assert.equal(typeof large[0].searchMask,"number");
    assert.equal(small[0].searchMask,undefined);
    const row={name:"different",searchMask:0, get search(){throw Error("unnecessary substring scan")}};
    assert.equal(L.textTier(row,"z",["z"],L.searchLetterMask("z")),-1);
    assert.equal(L.textTier(row,"different",["different"],L.searchLetterMask("different")),0);
});
test("catalog ranking and keyboard/initial recovery match unmasked results",()=>{
    const items=apps(1024).concat([{id:"only-id"},{id:"special",name:"Café Ｚ😀 한글",keywords:["K","한"]}]);
    const index=L.buildIndex(items), unmasked=index.map(r=>({...r,searchMask:undefined}));
    const a=L.createRanker(index), b=L.createRanker(unmasked);
    let count=0;
    for(const q of queries.concat(["only-id","카페","café","Ｚ","😀","K","한","ㅈㄹ","a","ap","app","appz","a",""])){
        for(const category of ["","Utility","Graphics","missing"]){
            for(const recover of [true,false]){
                assert.deepEqual(L.ranked(index,q,category,recover),L.ranked(unmasked,q,category,recover));
                count++;
            }
            assert.deepEqual(a(q,category),b(q,category));
        }
    }
    assert.equal(count,296);
});
test("indexed tasks match direct search with mixed Unicode and no stale index",()=>{
    const rows=tasks().concat([{text:"ＢＬＥＮＤＥＲ ᄏᄅᄐ 😀"},{text:"Café"},{text:"가나다 q"},null]);
    const index=T.buildTaskSearchIndex(rows);
    assert.equal(T.searchIndexedTasks(index,""),rows);
    let count=0;
    for(const a of queries)for(const b of ["","blender","ㅋㄹㅌ","q","😀","café","한"]){
        const query=a+" "+b;
        assert.deepEqual(T.searchIndexedTasks(index,query),T.searchTasks(rows,query));
        count++;
    }
    assert.equal(count,161);
    assert.ok(index.records.some(r=>typeof r.mask==="number"));
    assert.deepEqual(T.searchIndexedTasks(T.buildTaskSearchIndex([{text:"새 작업"}]),"blender"),[]);
});
