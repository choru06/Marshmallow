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

test("horizontal clipping and zero-size targets cannot move the reading viewport",()=>{
    const canvas={visible:true};
    const clip={visible:true,clip:true,width:100,height:200,parent:canvas,mapToItem:(_,x,y)=>({x,y:y+100})};
    for(let offset=-150;offset<=150;offset++) {
        const child={visible:true,width:20,height:40,parent:clip,mapToItem:(_,x,y)=>({x:x+offset,y:y+150})};
        const b=G.visibleBounds(child,canvas);
        if(offset+20<=0||offset>=100) assert.equal(b,null);
        else {assert.equal(b.top,150);assert.equal(b.bottom,190);}
        child.width=0;assert.equal(G.visibleBounds(child,canvas),null);
    }
});
