// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const G=require("./qml_js_loader")("ToastGeometry.js");
test("arrivals and removals preserve a surviving visible reading anchor",()=>{
    for(let height of [80,150,300,600]) for(let pos=0;pos<700;pos+=5)
    for(let insert of [0,30,100,250]) {
        const rows=Array.from({length:8},(_,i)=>({key:String(i),y:22+i*100,height:90}));
        const keys=new Set(rows.map(r=>r.key));
        const anchor=G.anchor(rows,keys,pos,height,0,false);
        if(pos===0){assert.equal(anchor,null);continue;}
        if(!anchor)continue;
        const changed=rows.map(r=>({...r,y:r.y+insert}));
        const next=G.anchoredPosition(anchor,changed,pos,0,850+insert,height);
        assert.ok(next>=0 && next<=Math.max(0,850+insert-height));
        if(pos+insert<=850+insert-height) assert.equal(next,pos+insert);
    }
});
test("manual motion and expired anchors never force a jump",()=>{
    const rows=[{key:"a",y:10,height:100},{key:"b",y:120,height:100},{key:"c",y:230,height:100}];
    assert.equal(G.anchor(rows,new Set(["a","b","c"]),50,150,0,true),null);
    assert.equal(G.anchor(rows,new Set(["b","c"]),50,150,0,false).key,"b");
    assert.equal(G.anchoredPosition({key:"missing",offset:0},rows,50,0,400,200),50);
    assert.equal(G.anchoredPosition(null,rows,50,0,100,200),0);
});
