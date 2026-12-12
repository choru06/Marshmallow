const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const qml = fs.readFileSync(path.join(__dirname,"../qml/ReferenceBoard.qml"),"utf8");
const binding = qml.match(/readonly property var visibleCards: ([\s\S]*?)\n    readonly property int selectedIndex:/)[1];
const helpers = qml.includes("    function cardSearchKey(")
    ? qml.slice(qml.indexOf("    function cardSearchKey("),qml.indexOf("    function syncCards(")) : "";
const view = new Function("cards","group","query","cardSearchIndex",helpers+"\nreturn "+binding);
const indexFor = rows => ({rows,keys:null});
const rows = [
    {id:"1",name:"캐릭터.png",groupName:"납품"},
    {id:"2",name:"캐릭터.png".normalize("NFD"),groupName:"렌더".normalize("NFD")},
    {id:"3",name:"Cafe\u0301.JPG",groupName:"Look Dev"},
    {id:"4",name:"Mesh.png",groupName:"Cafe\u0301"},
    {id:"5",name:"other.png",groupName:""}
];
const ids = list => list.map(r=>r.id);
test("NFC and NFD Korean names and groups share search results without rewriting display names",()=>{
    const index=indexFor(rows);
    for(const q of ["캐릭터","캐릭터".normalize("NFD")])
        assert.deepEqual(ids(view(rows,"",q,index)),["1","2"]);
    for(const q of ["렌더","렌더".normalize("NFD")])
        assert.deepEqual(ids(view(rows,"",q,index)),["2"]);
    assert.equal(rows[1].name,"캐릭터.png".normalize("NFD"));
});
test("canonical Latin accents, case and spaces preserve literal substring matching",()=>{
    const index=indexFor(rows);
    for(const q of ["  CAFÉ  ","cafe\u0301","CAFÉ".normalize("NFD")])
        assert.deepEqual(ids(view(rows,"",q,index)),["3","4"]);
    assert.deepEqual(ids(view(rows,"","jpg look",index)),["3"]);
    assert.deepEqual(ids(view(rows,"","mesh",index)),["4"]);
    assert.deepEqual(ids(view(rows,"","cafe",index)),[]);
});
test("group selection stays exact and ordered; blank search never builds keys",()=>{
    const index=indexFor(rows);
    assert.deepEqual(ids(view(rows,"","  ",index)),ids(rows));
    assert.deepEqual(ids(view(rows,"렌더".normalize("NFD"),"",index)),["2"]);
    assert.deepEqual(ids(view(rows,"렌더","",index)),[]);
    assert.equal(index.keys,null);
    assert.deepEqual(ids(view(rows,"납품","캐릭터",index)),["1"]);
    assert.equal(index.keys.length,rows.length);
});
test("one immutable card snapshot reuses keys across search and group changes",()=>{
    const index=indexFor(rows);
    assert.deepEqual(ids(view(rows,"","other",index)),["5"]);
    const keys=index.keys;
    assert.ok(Array.isArray(keys));
    assert.deepEqual(ids(view(rows,"","캐릭터",index)),["1","2"]);
    assert.deepEqual(ids(view(rows,"Look Dev","café",index)),["3"]);
    assert.equal(index.keys,keys);
    assert.deepEqual(ids(view(rows,"","",index)),ids(rows));
    assert.equal(index.keys,keys);
});
test("new board observation cannot reuse stale keys even when card IDs are unchanged",()=>{
    const index=indexFor(rows);
    view(rows,"","other",index);
    const updated=rows.map(r=>r.id==="5"?{...r,name:"새로운.png",groupName:"새 그룹"}:r);
    assert.deepEqual(ids(view(updated,"","other",index)),[]);
    assert.deepEqual(ids(view(updated,"","새로운",index)),["5"]);
    assert.deepEqual(ids(view(updated,"새 그룹","새",index)),["5"]);
    const fresh=indexFor(updated);
    assert.deepEqual(ids(view(updated,"","새",fresh)),["5"]);
    assert.deepEqual(ids(view(rows,"","other",index)),["5"]);
});
