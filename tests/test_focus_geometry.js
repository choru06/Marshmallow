// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const G=require("./qml_js_loader")("FocusGeometry.js");
test("viewport clamps and minimally reveals small or tall targets",()=>{
    for(const origin of [-50,0,30]) for(const height of [40,100,240,600])
    for(const content of [0,100,500,1000]) for(let p=-100;p<=1200;p+=13)
    for(const size of [20,50,240,800]) {
        const top=origin+content/3, bottom=top+size;
        const n=G.reveal(p,origin,content,height,top,bottom,6,false);
        assert.ok(n>=origin && n<=origin+Math.max(0,content-height));
        assert.equal(G.reveal(n,origin,content,height,top,bottom,6,false),n);
        const inset=Math.min(6,height/4);
        if(p>=origin&&p<=origin+Math.max(0,content-height)
            && ((top>=p+inset&&bottom<=p+height-inset)
                || (size>height-2*inset&&p>=top-inset&&p<=bottom-height+inset)))
            assert.equal(n,p);
    }
    assert.equal(G.reveal(250,0,730,240,150,630,6,false),250);
    assert.equal(G.reveal(250,0,730,240,150,630,6,true),144);
    assert.equal(G.reveal(400,0,200,240,NaN,NaN,6,false),0);
});
test("nested clipping and transformed corners define the painted bounds",()=>{
    const canvas={visible:true};
    const clip={visible:true,clip:true,width:100,height:50,parent:canvas,mapToItem:(_,x,y)=>({x,y:y+100})};
    const child={visible:true,width:20,height:100,parent:clip,mapToItem:(_,x,y)=>({x,y:90+x+y*2})};
    const b=G.visibleBounds(child,canvas);
    assert.equal(b.top,100);assert.equal(b.bottom,150);
    clip.height=0;assert.equal(G.visibleBounds(child,canvas),null);
    clip.height=50;clip.visible=false;assert.equal(G.visibleBounds(child,canvas),null);
    const foreign={visible:true,parent:{},mapToItem:()=>{throw Error("foreign mapping");}};
    assert.equal(G.visibleBounds(foreign,canvas),null);
});

function mappedItem(parent, x, y, width, height, clip=false, transform=(u,v)=>({x:u,y:v})) {
    return {parent,visible:true,clip,width,height,mapToItem:(_,u,v)=>{
        const p=transform(u,v);
        return {x:x+p.x,y:y+p.y};
    }};
}
function expectBounds(item,canvas,top,bottom) {
    const b=G.visibleBounds(item,canvas);
    assert.ok(b);
    assert.ok(Math.abs(b.top-top)<1e-8, "incorrect top: "+b.top);
    assert.ok(Math.abs(b.bottom-bottom)<1e-8, "incorrect bottom: "+b.bottom);
}
test("horizontal clipping never scrolls toward a fully hidden focus",()=>{
    const canvas={visible:true};
    const clip=mappedItem(canvas,0,100,50,300,true);
    for(const x of [-40,50,60]) {
        const child=mappedItem(clip,x,290,40,40);
        const b=G.visibleBounds(child,canvas);
        assert.equal(b,null);
        assert.equal(G.reveal(0,0,600,240,b?.top,b?.bottom,6,true),0);
    }
    expectBounds(mappedItem(clip,40,290,40,40),canvas,290,330);
});
test("transformed clips and targets intersect before projecting to Y",()=>{
    const canvas={visible:true};
    // A sheared rectangle has vertical range 0..200, but at x=0..10
    // its painted range ends at 110, not 200.
    const clip=mappedItem(canvas,0,0,100,100,true,(x,y)=>({x,y:x+y}));
    expectBounds(mappedItem(clip,0,0,10,200),canvas,0,110);
    // Same clip in the opposite winding; mirrored transforms retain area.
    const mirrored=mappedItem(canvas,100,100,100,100,true,(x,y)=>({x:-x,y:y-x}));
    expectBounds(mappedItem(mirrored,0,0,10,200),canvas,0,110);
    // A diamond touching a corner of the target does not expose a pixel.
    const diamond=mappedItem(canvas,100,0,50,50,true,(x,y)=>({x:x-y,y:x+y}));
    assert.equal(G.visibleBounds(mappedItem(diamond,50,0,20,20),canvas),null);
    expectBounds(mappedItem(diamond,50,10,30,50),canvas,20,60);
    // A sloped target clipped horizontally must also lose its hidden Y tail.
    const band=mappedItem(canvas,0,0,20,200,true);
    expectBounds(mappedItem(band,0,0,100,10,false,(x,y)=>({x,y:x+y})),canvas,0,30);
});
test("nested clips have a common painted region, not just common Y",()=>{
    const canvas={visible:true,clip:true,width:1,height:1};
    const outer=mappedItem(canvas,0,0,30,100,true);
    const inner=mappedItem(outer,60,0,30,100,true);
    assert.equal(G.visibleBounds(mappedItem(inner,0,0,100,100),canvas),null);
    expectBounds(mappedItem(canvas,200,300,10,20),canvas,300,320);
    assert.equal(G.visibleBounds(mappedItem(canvas,0,0,0,50),canvas),null);
    assert.equal(G.visibleBounds(mappedItem(canvas,0,0,30,50,false,(x,y)=>({x:0,y:x+y})),canvas),null);
    assert.equal(G.visibleBounds(mappedItem(canvas,0,0,30,50,false,(x,y)=>({x:Infinity,y})),canvas),null);
});
test("axis-aligned nested clips match independent rectangle intersection",()=>{
    const canvas={visible:true};
    let cases=0;
    for(const x of [-30,-10,0,10,20,40,60,80])
    for(const y of [-30,-10,0,10,20,40,60,80])
    for(const w of [1,10,40,100])
    for(const h of [1,10,40,100])
    for(const offset of [-10,0,20,60]) {
        const outer=mappedItem(canvas,0,0,60,60,true);
        const inner=mappedItem(outer,offset,15,40,50,true);
        const item=mappedItem(inner,x,y,w,h);
        const left=Math.max(0,offset,x), right=Math.min(60,offset+40,x+w);
        const top=Math.max(0,15,y), bottom=Math.min(60,65,y+h);
        if(right<=left||bottom<=top) assert.equal(G.visibleBounds(item,canvas),null);
        else expectBounds(item,canvas,top,bottom);
        ++cases;
    }
    assert.equal(cases,4096);
});
