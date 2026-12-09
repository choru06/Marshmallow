// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const G=require("./qml_js_loader")("ImeLookupLogic.js");

test("table identity and command intent preserve only the observed lookup",()=>{
    const rows=[{index:0,label:"1",text:"한"},{index:1,label:"2",text:"글"}];
    const a={rows,previous:true,following:false};
    assert.ok(G.sameTable(a,{...a,rows:rows.map(x=>({...x}))}));
    assert.ok(!G.sameTable(a,{...a,rows:[...rows].reverse()}));
    assert.ok(!G.sameTable(a,{...a,following:true}));
    assert.ok(!G.sameTable(a,{...a,rows:[{...rows[0],text:"다"},rows[1]]}));
    assert.ok(G.uniqueIndices(rows));
    assert.ok(!G.uniqueIndices([rows[0],{...rows[1],index:0}]));
    const intent={provider:{},session:{},revision:4,output:"DP-1",action:"select",index:0,allowed:true};
    assert.ok(G.sameIntent(intent,{...intent}));
    for(const [key,value] of [["provider",{}],["session",{}],["revision",5],["output","DP-2"],["action","next"],["index",1],["allowed",false]])
        assert.ok(!G.sameIntent(intent,{...intent,[key]:value}));
});

test("popup geometry is bounded on every output and prefers a readable caret side",()=>{
    for(const width of [1,8,16,48,180,360,1920])
        for(const height of [1,8,16,48,100,240,1080])
            for(const y of [-100,0,10,height/2,height-5,height+100])
                for(const desired of [1,48,68,120,2000,NaN])
                    for(const rect of [[-1910,y,1,20],[0,0,0,0],[-1910,y,1,-1]]) {
                        const p=G.popupGeometry(width,height,-1920,0,rect,desired);
                        assert.ok([p.x,p.y,p.width,p.height].every(Number.isFinite));
                        assert.ok(p.x>=0 && p.y>=0 && p.width>=1 && p.height>=1);
                        assert.ok(p.x+p.width<=width+1e-8 && p.y+p.height<=height+1e-8);
                    }
    const below=G.popupGeometry(300,400,0,0,[20,20,1,20],100);
    assert.equal(below.side,"below"); assert.equal(below.y,46);
    const above=G.popupGeometry(300,400,0,0,[20,370,1,20],100);
    assert.equal(above.side,"above"); assert.equal(above.y+above.height,364);
    const cropped=G.popupGeometry(300,400,0,0,[20,220,1,20],500);
    assert.equal(cropped.side,"above"); assert.equal(cropped.y+cropped.height,214);
    assert.equal(G.popupGeometry(NaN,100,0,0,[],100).width,0);
});

test("cursor scrolling moves only enough to reveal the row and stays in bounds",()=>{
    assert.equal(G.scrollOffset(0,60,48,200,1000),0);
    assert.equal(G.scrollOffset(0,260,48,200,1000),108);
    assert.equal(G.scrollOffset(200,60,48,200,1000),60);
    assert.equal(G.scrollOffset(800,990,48,200,1000),800);
    for(const current of [0,10,100,800,1000])
        for(const top of [0,10,300,800,950])
            for(const height of [48,100,200])
                for(const viewport of [20,48,150,400]){
                    const next=G.scrollOffset(current,top,height,viewport,1000);
                    assert.ok(next>=0&&next<=1000-viewport);
                }
});
