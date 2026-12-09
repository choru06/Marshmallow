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

test("horizontal and transformed clipping never reveal unpainted focus",()=>{
    const canvas={visible:true};
    const box=(parent,w,h,map,clip=false)=>({visible:true,width:w,height:h,parent,clip,mapToItem:(_,x,y)=>map(x,y)});
    const c=box(canvas,100,100,(x,y)=>({x,y}),true);
    assert.equal(G.visibleBounds(box(c,20,30,(x,y)=>({x:x+110,y:y+30})),canvas),null);
    assert.equal(G.visibleBounds(box(c,20,30,(x,y)=>({x:x+100,y:y+30})),canvas),null);
    const partial=box(c,20,60,(x,y)=>({x:x+90,y:y+80-x}));
    assert.equal(G.visibleBounds(partial,canvas).top,70);
    assert.equal(G.visibleBounds(partial,canvas).bottom,100);
    const diamond=box(canvas,100,100,(x,y)=>({x:x-y,y:x+y}),true);
    assert.equal(G.visibleBounds(box(diamond,5,5,(x,y)=>({x:x+90,y:y+5})),canvas),null);
    const mirrored=box(canvas,100,100,(x,y)=>({x:100-x,y}),true);
    const mirroredBounds=G.visibleBounds(box(mirrored,20,30,(x,y)=>({x:x+10,y:y+10})),canvas);
    assert.equal(mirroredBounds.top,10);
    assert.equal(mirroredBounds.bottom,40);
    assert.equal(G.visibleBounds(box(c,20,30,(x,y)=>({x:10,y:y+30})),canvas),null);
});
test("axis aligned clips match independent positive-area intersections",()=>{
    const canvas={visible:true};
    for(let x=-120;x<=120;x+=7)for(let y=-120;y<=120;y+=7)for(const w of [1,20,90])for(const h of [1,20,90]){
        const clip={visible:true,clip:true,width:100,height:100,parent:canvas,mapToItem:(_,a,b)=>({x:a,y:b})};
        const child={visible:true,width:w,height:h,parent:clip,mapToItem:(_,a,b)=>({x:x+a,y:y+b})};
        const top=Math.max(0,y),bottom=Math.min(100,y+h);
        const expected=Math.max(0,x)<Math.min(100,x+w)&&top<bottom?{top,bottom}:null;
        const actual=G.visibleBounds(child,canvas);
        if(!expected)assert.equal(actual,null);
        else {assert.ok(Math.abs(actual.top-top)<1e-9);assert.ok(Math.abs(actual.bottom-bottom)<1e-9);}
    }
});

test("horizontal viewport clips the painted quad without clipping vertical reveal",()=>{
    const canvas={visible:true};
    for(let x=-150;x<=150;x++)for(const left of [-50,0,50]) {
        const child={visible:true,width:20,height:40,parent:canvas,mapToItem:(_,a,b)=>({x:x+a,y:500+b+a})};
        const a=Math.max(0,left-x),b=Math.min(20,left+100-x);
        const result=G.visibleBounds(child,canvas,left,left+100);
        if(a>=b)assert.equal(result,null);
        else {assert.ok(Math.abs(result.top-(500+a))<1e-9);assert.ok(Math.abs(result.bottom-(540+b))<1e-9);}
    }
    const child={visible:true,width:20,height:40,parent:canvas,mapToItem:(_,a,b)=>({x:a+10,y:b+500})};
    assert.equal(G.visibleBounds(child,canvas,0,0),null);
    assert.equal(G.visibleBounds(child,canvas,NaN,100),null);
    assert.equal(G.visibleBounds(child,canvas,0,undefined),null);
    assert.equal(G.visibleBounds(child,canvas,0,100).top,500);
});

test("caret reveal uses transformed local coordinates, clips ancestors and keeps tall editor context",()=>{
    const canvas={visible:true};
    const ancestor={visible:true,clip:true,width:100,height:400,parent:canvas,
        mapToItem:(_,x,y)=>({x,y:y+100})};
    const editor={visible:true,width:100,height:500,parent:ancestor,
        cursorRectangle:{x:20,y:240,width:2,height:20},
        mapToItem:(_,x,y)=>({x,y:y+100})};
    const bounds=G.editBounds(editor,canvas);
    assert.equal(bounds.top,340); assert.equal(bounds.bottom,360);
    assert.equal(G.reveal(280,0,700,240,bounds.top,bounds.bottom,6,false),280);
    assert.equal(G.reveal(0,0,700,240,bounds.top,bounds.bottom,6,false),126);
    editor.cursorRectangle={x:20,y:395,width:2,height:20};
    assert.equal(G.editBounds(editor,canvas).bottom,500);
    editor.cursorRectangle={x:200,y:400,width:2,height:20};
    assert.equal(G.editBounds(editor,canvas).top,100);
    assert.equal(G.editBounds(editor,canvas).bottom,500);
});

// Baseline polygon implementation, frozen at the Wave 7 integration.
function mappedQuad(item, canvas, localRect) {
    if (!(item.width>0 && item.height>0)) return null;
    let left=0, top=0, right=item.width, bottom=item.height;
    if (localRect) {
        if (![localRect.x,localRect.y,localRect.width,localRect.height].every(Number.isFinite)) return null;
        left=Math.max(left,localRect.x); top=Math.max(top,localRect.y);
        right=Math.min(right,localRect.x+localRect.width); bottom=Math.min(bottom,localRect.y+localRect.height);
        if (!(right>left && bottom>top)) return null;
    }
    const quad=[item.mapToItem(canvas,left,top),item.mapToItem(canvas,right,top),
                item.mapToItem(canvas,right,bottom),item.mapToItem(canvas,left,bottom)];
    return quad.every(p=>Number.isFinite(p.x)&&Number.isFinite(p.y)) ? quad : null;
}
function cross(a,b,p) {
    return (b.x-a.x)*(p.y-a.y)-(b.y-a.y)*(p.x-a.x);
}
function signedArea(points) {
    // Translate to the first vertex to avoid cancellation at large origins.
    let area=0;
    for(let i=1;i+1<points.length;i++) area+=cross(points[0],points[i],points[i+1]);
    return area;
}
// Intersect convex painted quadrilaterals, not just their vertical extents.
// Clipping may leave a polygon with more than four vertices. Mirrored
// transforms reverse the winding, so determine the interior per clip.
function clipPolygon(points, quad) {
    const winding=Math.sign(signedArea(quad));
    if (!winding) return [];
    for(let i=0;i<quad.length && points.length;i++) {
        const a=quad[i], b=quad[(i+1)%quad.length], next=[];
        let previous=points[points.length-1], before=winding*cross(a,b,previous);
        for(const point of points) {
            const after=winding*cross(a,b,point);
            if ((before>=0)!==(after>=0)) {
                const ratio=before/(before-after);
                next.push({x:previous.x+(point.x-previous.x)*ratio,
                           y:previous.y+(point.y-previous.y)*ratio});
            }
            if(after>=0) next.push(point);
            previous=point;
            before=after;
        }
        points=next;
    }
    return points;
}
// Intersect only the horizontal viewport: vertically offscreen targets
// remain revealable, horizontally unreachable targets must not drag a page.
function clipX(points, edge, sign) {
    if (!points.length) return points;
    const next=[];
    let previous=points[points.length-1],before=sign*(previous.x-edge);
    for(const point of points) {
        const after=sign*(point.x-edge);
        if((before>=0)!==(after>=0)) {
            const ratio=before/(before-after);
            next.push({x:edge,y:previous.y+(point.y-previous.y)*ratio});
        }
        if(after>=0)next.push(point);
        previous=point;before=after;
    }
    return next;
}
function referenceBounds(item, canvas, left, right, localRect) {
    if (left && typeof left === "object") {
        localRect = left;
        left = undefined;
        right = undefined;
    }
    if (!item || !item.visible || item===canvas) return null;
    // Reject foreign focus before mapping any points.
    let ancestor=item.parent;
    while (ancestor && ancestor!==canvas) ancestor=ancestor.parent;
    if (ancestor!==canvas) return null;
    let points=mappedQuad(item,canvas,localRect);
    if (!points || !signedArea(points)) return null;
    ancestor=item.parent;
    while(ancestor && ancestor!==canvas) {
        if (!ancestor.visible) return null;
        if (ancestor.clip) {
            const quad=mappedQuad(ancestor,canvas);
            if (!quad) return null;
            points=clipPolygon(points,quad);
            if(points.length<3 || !signedArea(points)) return null;
        }
        ancestor=ancestor.parent;
    }
    if (left !== undefined || right !== undefined) {
        if (!Number.isFinite(left) || !Number.isFinite(right) || right<=left) return null;
        points=clipX(clipX(points,left,1),right,-1);
        if(points.length<3 || !signedArea(points)) return null;
    }
    const ys=points.map(p=>p.y);
    const top=Math.min(...ys), bottom=Math.max(...ys);
    return ancestor===canvas && Number.isFinite(top) && Number.isFinite(bottom)
        && bottom>top ? {top,bottom} : null;
}

// Explicit editing may reveal the insertion caret inside a tall editor.
// Use the real painted caret, never change editor scroll position or text.
function referenceEditBounds(item, canvas, left, right) {
    if (!item) return null;
    const cursor=item.cursorRectangle;
    return cursor ? referenceBounds(item,canvas,left,right,cursor) || referenceBounds(item,canvas,left,right)
                  : referenceBounds(item,canvas,left,right);
}

function assertBoundsClose(actual, expected) {
    if (expected === null) { assert.equal(actual, null); return; }
    assert.ok(actual !== null, "expected non-null bounds");
    assert.ok(Math.abs(actual.top - expected.top) <= 1e-9, `top ${actual.top} vs ${expected.top}`);
    assert.ok(Math.abs(actual.bottom - expected.bottom) <= 1e-9, `bottom ${actual.bottom} vs ${expected.bottom}`);
}
const workloads=require("./focus_geometry_fixture");
test("horizontal containment preserves the Wave 7 polygon and caret results",()=>{
    const cases=workloads();
    for (const key of ["mixed","contained","direct","caret"]) for(const row of cases[key]) {
        assertBoundsClose(G.visibleBounds(...row),referenceBounds(...row));
        if(key==="caret") {
            assertBoundsClose(G.editBounds(...row),referenceEditBounds(...row));
            assertBoundsClose(G.visibleBounds(...row,row[0].cursorRectangle),referenceBounds(...row,row[0].cursorRectangle));
        }
    }
});

test("edit reveal preserves the whole short control and uses the caret only for a tall one",()=>{
    const canvas={visible:true};
    const editor={visible:true,width:100,height:100,parent:canvas,
        cursorRectangle:{x:20,y:50,width:2,height:20},
        mapToItem:(_,x,y)=>({x,y:y+300})};
    for(const height of [112,120,240,1000]){
        const bounds=G.readingBounds(editor,canvas,0,100,height,6,true);
        assert.equal(bounds.top,300);
        assert.equal(bounds.bottom,400);
    }
    for(const height of [40,60,100,111]){
        const bounds=G.readingBounds(editor,canvas,0,100,height,6,true);
        assert.equal(bounds.top,350);
        assert.equal(bounds.bottom,370);
    }
    const full=G.readingBounds(editor,canvas,0,100,40,6,false);
    assert.equal(full.top,300);
    assert.equal(full.bottom,400);
    assert.equal(G.readingBounds(editor,canvas,101,200,120,6,true),null);
    assert.equal(G.readingBounds(editor,canvas,0,100,0,6,true),null);
    // Padding is clamped just like reveal(), including very small viewports.
    editor.height=8;
    editor.cursorRectangle={x:2,y:2,width:2,height:4};
    const short=G.readingBounds(editor,canvas,0,100,16,100,true);
    assert.equal(short.top,300);
    assert.equal(short.bottom,308);
});
