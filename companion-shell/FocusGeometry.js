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
// Map the same painted target for both shell scroll containers. Clipping
// ancestors bound the target; never scroll the parent to a nested editor's
// invisible content. The canvas itself is not a clip in content coordinates.
function paintedBounds(item, canvas) {
    const corners=[item.mapToItem(canvas,0,0),item.mapToItem(canvas,item.width,0),
                   item.mapToItem(canvas,0,item.height),item.mapToItem(canvas,item.width,item.height)];
    const ys=corners.map(p=>p.y), xs=corners.map(p=>p.x);
    return {top:Math.min(...ys),bottom:Math.max(...ys),left:Math.min(...xs),right:Math.max(...xs)};
}
function visibleBounds(item, canvas) {
    if (!item || !item.visible || item===canvas || !(item.width>0) || !(item.height>0)) return null;
    // Reject foreign focus before mapToItem: different windows may not
    // share a scene, and their coordinates must never affect this viewport.
    let ancestor=item.parent;
    while (ancestor && ancestor!==canvas) ancestor=ancestor.parent;
    if (ancestor!==canvas) return null;
    ancestor=item.parent;
    const bounds=paintedBounds(item,canvas);
    while(ancestor && ancestor!==canvas) {
        if (!ancestor.visible) return null;
        if (ancestor.clip) {
            if (ancestor.height<=0 || ancestor.width<=0) return null;
            const clipped=paintedBounds(ancestor,canvas);
            bounds.top=Math.max(bounds.top,clipped.top);
            bounds.bottom=Math.min(bounds.bottom,clipped.bottom);
            bounds.left=Math.max(bounds.left,clipped.left);
            bounds.right=Math.min(bounds.right,clipped.right);
        }
        ancestor=ancestor.parent;
    }
    return ancestor===canvas && [bounds.top,bounds.bottom,bounds.left,bounds.right].every(Number.isFinite)
        && bounds.bottom>bounds.top && bounds.right>bounds.left ? {top:bounds.top,bottom:bounds.bottom} : null;
}
