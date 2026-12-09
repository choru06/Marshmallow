// SPDX-License-Identifier: MIT
.pragma library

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
// Map the actual rectangle, in boundary order, into content coordinates.
// A vertical bounding interval alone cannot represent a horizontal clip or
// a rotated clip. Reject collapsed/non-convex or non-finite projections.
function cross(a, b, p) {
    return (b.x-a.x)*(p.y-a.y)-(b.y-a.y)*(p.x-a.x);
}
function mappedQuad(item, canvas) {
    if (!Number.isFinite(item.width) || !Number.isFinite(item.height)
            || item.width<=0 || item.height<=0) return null;
    const points=[item.mapToItem(canvas,0,0),item.mapToItem(canvas,item.width,0),
                  item.mapToItem(canvas,item.width,item.height),item.mapToItem(canvas,0,item.height)];
    if (!points.every(p=>Number.isFinite(p.x)&&Number.isFinite(p.y))) return null;
    const winding=Math.sign(cross(points[0],points[1],points[2]));
    if (!winding) return null;
    for (let i=0;i<4;++i) {
        const turn=cross(points[i],points[(i+1)%4],points[(i+2)%4]);
        if (!Number.isFinite(turn) || Math.sign(turn)!==winding) return null;
    }
    return {points,winding};
}
// Clip a convex polygon against one rectangular ancestor's transformed
// edges. Keep the winding (including mirrored transforms) explicit. Only
// intersections on the boundary are retained; touching is not visible area.
function clipPolygon(points, quad) {
    for (let i=0;i<4 && points.length;++i) {
        const a=quad.points[i], b=quad.points[(i+1)%4];
        const clipped=[];
        let previous=points[points.length-1];
        let before=quad.winding*cross(a,b,previous);
        for (const point of points) {
            const after=quad.winding*cross(a,b,point);
            if (!Number.isFinite(before)||!Number.isFinite(after)) return [];
            if ((before>=0)!==(after>=0)) {
                const t=before/(before-after);
                const x=previous.x+(point.x-previous.x)*t;
                const y=previous.y+(point.y-previous.y)*t;
                if (!Number.isFinite(t)||!Number.isFinite(x)||!Number.isFinite(y)) return [];
                clipped.push({x,y});
            }
            if (after>=0) clipped.push(point);
            previous=point;
            before=after;
        }
        points=clipped;
    }
    return points;
}
function paintedBounds(points) {
    if (points.length<3) return null;
    let top=points[0].y, bottom=top, area=0;
    for (let i=1;i<points.length;++i) {
        top=Math.min(top,points[i].y);
        bottom=Math.max(bottom,points[i].y);
        if (i>1) area+=cross(points[0],points[i-1],points[i]);
    }
    return Number.isFinite(area) && area!==0 && bottom>top ? {top,bottom} : null;
}
// Shared by both shell scroll containers. Intersect all inner clips before
// projecting to the vertical scroll axis. The canvas itself must not clip:
// off-viewport content is precisely what the outer scroll view can reveal.
function visibleBounds(item, canvas) {
    if (!item || !item.visible || item===canvas) return null;
    // Reject foreign focus before mapToItem; different windows may not share
    // a scene. Check visibility before doing any coordinate conversion.
    const clips=[];
    let ancestor=item.parent;
    while (ancestor && ancestor!==canvas) {
        if (!ancestor.visible) return null;
        if (ancestor.clip) clips.push(ancestor);
        ancestor=ancestor.parent;
    }
    if (ancestor!==canvas) return null;
    const target=mappedQuad(item,canvas);
    if (!target) return null;
    let points=target.points;
    for (const clip of clips) {
        const quad=mappedQuad(clip,canvas);
        if (!quad) return null;
        points=clipPolygon(points,quad);
        if (points.length<3) return null;
    }
    return paintedBounds(points);
}
