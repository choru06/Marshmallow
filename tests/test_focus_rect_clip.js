// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {load,canvas,box,equivalent,rect}=require("./focus_rect_fixture");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/FocusGeometry.js"),"utf8");
const api=load(source);
// Independent polygon oracle, from baseline da4bce187ead90236a5bd12cf4e152bbd63aafb8.
const reference=load("// SPDX-License-Identifier: MIT\n// Observe only ancestors of the active focus, excluding the scrolling\n// canvas itself (its coordinates move during every normal scroll).\nfunction focusPath(item, canvas) {\n    if (!item || !canvas || item === canvas) return [];\n    const path = [];\n    while (item && item !== canvas) {\n        path.push(item);\n        item = item.parent;\n    }\n    return item === canvas ? path : [];\n}\n\nfunction clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }\nfunction range(origin, contentHeight, height) {\n    return {low:origin, high:origin+Math.max(0,contentHeight-height)};\n}\nfunction reveal(position, origin, contentHeight, height, top, bottom, padding, alignTall) {\n    if (![position,origin,contentHeight,height].every(Number.isFinite) || height<=0) return position;\n    const bounds=range(origin,contentHeight,height);\n    let next=clamp(position,bounds.low,bounds.high);\n    if (!Number.isFinite(top)||!Number.isFinite(bottom)||bottom<=top) return next;\n    const inset=clamp(Number.isFinite(padding)?padding:0,0,height/4);\n    if (bottom-top>height-2*inset) {\n        // A new focus starts at the top. A layout update instead preserves\n        // a viewport already inside the large target, including a long editor.\n        if (alignTall) next=top-inset;\n        else next=clamp(next,top-inset,bottom-height+inset);\n    } else if (top<next+inset) next=top-inset;\n    else if (bottom>next+height-inset) next=bottom-height+inset;\n    return clamp(next,bounds.low,bounds.high);\n}\n// Map the same painted target for both shell scroll containers. Clipping\n// ancestors bound the target; never scroll the parent to a nested editor's\n// invisible content. The canvas itself is not a clip in content coordinates.\nfunction mappedQuad(item, canvas, localRect) {\n    if (!(item.width>0 && item.height>0)) return null;\n    let left=0, top=0, right=item.width, bottom=item.height;\n    if (localRect) {\n        if (![localRect.x,localRect.y,localRect.width,localRect.height].every(Number.isFinite)) return null;\n        left=Math.max(left,localRect.x); top=Math.max(top,localRect.y);\n        right=Math.min(right,localRect.x+localRect.width); bottom=Math.min(bottom,localRect.y+localRect.height);\n        if (!(right>left && bottom>top)) return null;\n    }\n    const quad=[item.mapToItem(canvas,left,top),item.mapToItem(canvas,right,top),\n                item.mapToItem(canvas,right,bottom),item.mapToItem(canvas,left,bottom)];\n    return quad.every(p=>Number.isFinite(p.x)&&Number.isFinite(p.y)) ? quad : null;\n}\nfunction cross(a,b,p) {\n    return (b.x-a.x)*(p.y-a.y)-(b.y-a.y)*(p.x-a.x);\n}\nfunction signedArea(points) {\n    // Translate to the first vertex to avoid cancellation at large origins.\n    let area=0;\n    for(let i=1;i+1<points.length;i++) area+=cross(points[0],points[i],points[i+1]);\n    return area;\n}\n// Intersect convex painted quadrilaterals, not just their vertical extents.\n// Clipping may leave a polygon with more than four vertices. Mirrored\n// transforms reverse the winding, so determine the interior per clip.\nfunction clipPolygon(points, quad) {\n    const winding=Math.sign(signedArea(quad));\n    if (!winding) return [];\n    for(let i=0;i<quad.length && points.length;i++) {\n        const a=quad[i], b=quad[(i+1)%quad.length], next=[];\n        let previous=points[points.length-1], before=winding*cross(a,b,previous);\n        for(const point of points) {\n            const after=winding*cross(a,b,point);\n            if ((before>=0)!==(after>=0)) {\n                const ratio=before/(before-after);\n                next.push({x:previous.x+(point.x-previous.x)*ratio,\n                           y:previous.y+(point.y-previous.y)*ratio});\n            }\n            if(after>=0) next.push(point);\n            previous=point;\n            before=after;\n        }\n        points=next;\n    }\n    return points;\n}\n// Intersect only the horizontal viewport: vertically offscreen targets\n// remain revealable, horizontally unreachable targets must not drag a page.\nfunction clipX(points, edge, sign) {\n    if (!points.length) return points;\n    const next=[];\n    let previous=points[points.length-1],before=sign*(previous.x-edge);\n    for(const point of points) {\n        const after=sign*(point.x-edge);\n        if((before>=0)!==(after>=0)) {\n            const ratio=before/(before-after);\n            next.push({x:edge,y:previous.y+(point.y-previous.y)*ratio});\n        }\n        if(after>=0)next.push(point);\n        previous=point;before=after;\n    }\n    return next;\n}\nfunction visibleBounds(item, canvas, left, right, localRect) {\n    if (left && typeof left === \"object\") {\n        localRect = left;\n        left = undefined;\n        right = undefined;\n    }\n    if (!item || !item.visible || item===canvas) return null;\n    // Reject foreign focus before mapping any points.\n    let ancestor=item.parent;\n    while (ancestor && ancestor!==canvas) ancestor=ancestor.parent;\n    if (ancestor!==canvas) return null;\n    let points=mappedQuad(item,canvas,localRect);\n    if (!points || !signedArea(points)) return null;\n    ancestor=item.parent;\n    while(ancestor && ancestor!==canvas) {\n        if (!ancestor.visible) return null;\n        if (ancestor.clip) {\n            const quad=mappedQuad(ancestor,canvas);\n            if (!quad) return null;\n            points=clipPolygon(points,quad);\n            if(points.length<3 || !signedArea(points)) return null;\n        }\n        ancestor=ancestor.parent;\n    }\n    if (left !== undefined || right !== undefined) {\n        if (!Number.isFinite(left) || !Number.isFinite(right) || right<=left) return null;\n        points=clipX(clipX(points,left,1),right,-1);\n        if(points.length<3 || !signedArea(points)) return null;\n    }\n    const ys=points.map(p=>p.y);\n    const top=Math.min(...ys), bottom=Math.max(...ys);\n    return ancestor===canvas && Number.isFinite(top) && Number.isFinite(bottom)\n        && bottom>top ? {top,bottom} : null;\n}\n\n// Explicit editing may reveal the insertion caret inside a tall editor.\n// Use the real painted caret, never change editor scroll position or text.\nfunction editBounds(item, canvas, left, right) {\n    if (!item) return null;\n    const cursor=item.cursorRectangle;\n    return cursor ? visibleBounds(item,canvas,left,right,cursor) || visibleBounds(item,canvas,left,right)\n                  : visibleBounds(item,canvas,left,right);\n}\n");
test("axis-aligned clipping avoids edge traversal while rotated quads retain it",()=>{
    let calls=0;
    const g=load(source,()=>++calls),p=rect(0,0,10,10),q=rect(-1,-1,20,20);
    assert.deepEqual(g.clipPolygon(p,q),p);
    assert.equal(calls,0);
    assert.deepEqual(g.clipPolygon(p,rect(10,0,3,10)),[]);
    assert.deepEqual(g.clipPolygon(p,rect(5,6,10,10)),rect(5,6,5,4));
    const rotated=[{x:5,y:0},{x:10,y:5},{x:5,y:10},{x:0,y:5}];
    g.clipPolygon(p,rotated);
    assert.ok(calls>0);
});
test("clipping preserves painted bounds for nested, mirrored and transformed targets",()=>{
    let seed=319411;
    const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
    for(let i=0;i<50000;i++) {
        let parent=canvas;
        for(let j=0;j<i%5;j++)parent=box(parent,rnd()*200-100,rnd()*200-100,1+rnd()*200,1+rnd()*200,
            i%3===0?rnd()*3:0,rnd()<.5,true);
        const item=box(parent,rnd()*200-100,rnd()*200-100,1+rnd()*200,1+rnd()*200,
            i%4===0?rnd()*3:0,rnd()<.5,false);
        const left=i%2?-50:undefined,right=i%2?50:undefined;
        assert.ok(equivalent(reference.visibleBounds(item,canvas,left,right),api.visibleBounds(item,canvas,left,right)),"case "+i);
    }
});
test("axis-aligned and mirrored edge contacts have no positive painted area",()=>{
    for(const mirror of [false,true])for(const x of [-20,0,10,20,30]) {
        const p=box(canvas,0,0,20,20,0,false,true);
        const item=box(p,x,5,10,10,0,mirror,false);
        const left=mirror?x-10:x,right=mirror?x:x+10;
        assert.deepEqual(api.visibleBounds(item,canvas),Math.max(left,0)<Math.min(right,20)?{top:5,bottom:15}:null);
    }
});

test("caret local rectangles preserve current main behavior",()=>{
    let seed=83019;
    const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
    for(let i=0;i<30000;i++){
        const parent=box(canvas,0,0,100,300,i%3?0:.15,i%2===0,true);
        const item=box(parent,rnd()*80-20,rnd()*80-20,120,600,i%5?0:.35,i%7===0,false);
        item.cursorRectangle={x:rnd()*160-20,y:rnd()*640-20,width:i%9?2:0,height:10+rnd()*15};
        const left=i%2?-50:undefined,right=i%2?50:undefined;
        assert.ok(equivalent(reference.editBounds(item,canvas,left,right),api.editBounds(item,canvas,left,right)),"caret "+i);
    }
});
