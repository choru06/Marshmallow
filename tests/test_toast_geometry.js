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

test("shadow yields to narrow or short outputs without consuming readable space",()=>{
    for(let w=1;w<=800;w++) for(let h of [1,32,96,120,140,240,480,1080]) {
        const p=G.shadowPadding(w,h);
        assert.ok(Number.isInteger(p)&&p>=0&&p<=22);
        assert.ok(w-2*p>=Math.min(w,276));
        assert.ok(h-2*p>=Math.min(h,96));
        if(w>=320&&h>=140) assert.equal(p,22);
    }
    assert.equal(G.shadowPadding(NaN,Infinity),0);
});

test("island clearance consumes shadow before readable space",()=> {
    for(const w of [280,320,640])for(let h=64;h<=1000;h+=4)for(let b=0;b<=h+100;b+=10){
        const p=G.windowBudget(w,h,b,2);
        assert.ok(p.pad>=0&&p.pad<=22);
        assert.ok(p.top+p.height+2<=h);
        assert.ok(p.height-2*p.pad>=48);
        if(h-2-Math.max(56,b)>=96)assert.ok(p.height-2*p.pad>=96);
        if(h-2-Math.max(56,b)<96)assert.equal(p.pad,0);
    }
    assert.equal(G.windowBudget(640,240,200,2).pad,0);
});

test("collapsed output geometry sacrifices edges before the reading viewport",()=>{
    for(let w=1;w<=100;w++)for(let h=1;h<=100;h++)
    for(const edge of [0,2,20,100,NaN])for(const b of [0,56,1000,NaN]){
        const x=G.outputEdge(w,edge,true), available=w-2*x;
        const p=G.windowBudget(available,h,b,edge);
        assert.ok(x>=0&&available>=Math.min(w,48));
        assert.ok(p.top>=0&&p.height>=Math.min(48,h));
        assert.equal(p.top+p.height+p.bottomEdge,h);
        assert.ok(p.pad===0);
    }
    assert.equal(G.outputEdge(320,2,true),2);
    assert.equal(G.windowBudget(316,480,0,2).top,56);
    assert.deepEqual({...G.windowBudget(1,1,1000,2)},{pad:0,top:0,height:1,bottomEdge:0});
});

test("a burst retains the original offsets of every visible surviving candidate",()=>{
    const rows=[{key:"a",y:0,height:100},{key:"b",y:110,height:100},
        {key:"c",y:220,height:100},{key:"d",y:330,height:100}];
    const snapshot=G.anchorCandidates(rows,130,250,0,false);
    assert.deepEqual(Array.from(snapshot,row=>({...row})),[{key:"b",offset:-20},{key:"c",offset:90},{key:"d",offset:200}]);
    assert.equal(G.survivingAnchor(snapshot,new Set(["new","b","c","d"])),snapshot[0]);
    const changed=[{key:"new",y:0,height:150},{key:"a",y:160,height:100},
        {key:"c",y:270,height:100},{key:"d",y:380,height:100}];
    const candidate=G.survivingAnchor(snapshot,new Set(changed.map(r=>r.key)));
    assert.equal(candidate,snapshot[1]);
    assert.equal(G.anchoredPosition(candidate,changed,130,0,600,250),180);
    assert.equal(G.survivingAnchor(snapshot,new Set(["new","a"])),null);
    assert.equal(G.anchorCandidates(rows,0,250,0,false).length,0);
    assert.equal(G.anchorCandidates(rows,130,250,0,true).length,0);
});

test("returning to the top supersedes an unconsumed reader snapshot",()=>{
    const rows=[{key:"a",y:0,height:100},{key:"b",y:110,height:100},{key:"c",y:220,height:100}];
    const snapshot=G.carryReadingCandidates(null,rows,130,180,0,false);
    assert.equal(snapshot.length,2);
    assert.equal(G.carryReadingCandidates(snapshot,[],150,180,0,false),snapshot);
    assert.equal(G.carryReadingCandidates(snapshot,[],0,180,0,false).length,0);
    assert.equal(G.carryReadingCandidates(snapshot,[],130,180,0,true).length,0);
    assert.equal(G.carryReadingCandidates(snapshot,[],50,180,50,false).length,0);
});
