// SPDX-License-Identifier: MIT
.pragma library

// Observe only ancestors of the active focus, excluding the scrolling
// canvas itself (its coordinates move during every normal scroll).
function focusPath(item, canvas) {
    if (!item || !canvas || item === canvas) return [];
    const path = [];
    while (item && item !== canvas) {
        path.push(item);
        item = item.parent;
    }
    return item === canvas ? path : [];
}

function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }
function range(origin, contentHeight, height) {
    return {low:origin, high:origin+Math.max(0,contentHeight-height)};
}
function reveal(position, origin, contentHeight, height, top, bottom, padding, alignTall) {
    if (![position,origin,contentHeight,height].every(Number.isFinite) || height<=0) return position;
    const bounds=range(origin,contentHeight,height);
    let next=clamp(position,bounds.low,bounds.high);
    if (!Number.isFinite(top)||!Number.isFinite(bottom)||bottom<=top) return next;
    const inset=clamp(Number.isFinite(padding)?padding:0,0,height/4);
    if (bottom-top>height-2*inset) {
        // A new focus starts at the top. A layout update instead preserves
        // a viewport already inside the large target, including a long editor.
        if (alignTall) next=top-inset;
        else next=clamp(next,top-inset,bottom-height+inset);
    } else if (top<next+inset) next=top-inset;
    else if (bottom>next+height-inset) next=bottom-height+inset;
    return clamp(next,bounds.low,bounds.high);
}
// Map the same painted target for both shell scroll containers. Clipping
// ancestors bound the target; never scroll the parent to a nested editor's
// invisible content. The canvas itself is not a clip in content coordinates.
function mappedQuad(item, canvas) {
    if (!(item.width>0 && item.height>0)) return null;
    const quad=[item.mapToItem(canvas,0,0),item.mapToItem(canvas,item.width,0),
                item.mapToItem(canvas,item.width,item.height),item.mapToItem(canvas,0,item.height)];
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
    const area=signedArea(quad), winding=Math.sign(area);
    if (!winding) return [];
    // Most focused controls are already inside an axis-aligned clip. Prove
    // containment using the actual mapped corners, never their approximate
    // bounding box for a rotated/sheared quadrilateral.
    const a=quad[0], b=quad[1], c=quad[2], d=quad[3];
    if (Number.isFinite(area) && ((a.y===b.y && b.x===c.x && c.y===d.y && d.x===a.x)
            || (a.x===b.x && b.y===c.y && c.x===d.x && d.y===a.y))) {
        const left=Math.min(a.x,c.x), right=Math.max(a.x,c.x);
        const top=Math.min(a.y,c.y), bottom=Math.max(a.y,c.y);
        let inside=true;
        for (const point of points) {
            if (!(point.x>=left && point.x<=right && point.y>=top && point.y<=bottom)) {
                inside=false; break;
            }
        }
        if (inside) return points;
    }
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
function visibleBounds(item, canvas, left, right) {
    if (!item || !item.visible || item===canvas) return null;
    // Reject foreign focus before mapping any points.
    let ancestor=item.parent;
    while (ancestor && ancestor!==canvas) ancestor=ancestor.parent;
    if (ancestor!==canvas) return null;
    let points=mappedQuad(item,canvas);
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
        // The vertical reveal does not need new vertices when every mapped
        // point is already in the horizontal viewport.
        let inside=true;
        for (const point of points) {
            if (!(point.x>=left && point.x<=right)) { inside=false; break; }
        }
        if (!inside) {
            points=clipX(clipX(points,left,1),right,-1);
            if(points.length<3 || !signedArea(points)) return null;
        }
    }
    let top=Infinity, bottom=-Infinity;
    for (const point of points) {
        top=Math.min(top,point.y);
        bottom=Math.max(bottom,point.y);
    }
    return ancestor===canvas && Number.isFinite(top) && Number.isFinite(bottom)
        && bottom>top ? {top,bottom} : null;
}
