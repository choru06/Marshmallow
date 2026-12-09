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
/* Adapted from three.js r180, Box2.intersect/containsBox, MIT.
 * https://github.com/mrdoob/three.js/blob/0af9729d0c143a86a1d725d6e2c3ad83301f3f34/src/math/Box2.js
 * Changes: scalar QML coordinates, positive-area policy, exact rectangle
 * recognition and fallback to original polygon clipping.
 *
 * The MIT License
 *
 * Copyright © 2010-2025 three.js authors
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 * THE SOFTWARE.
 */
// Box2-style intersection is valid only for actual axis-aligned rectangles.
// A rotated/skewed quad's enclosing box is not its painted region.
function axisRect(points) {
    if (points.length !== 4) return null;
    const a=points[0], b=points[1], c=points[2], d=points[3];
    if (!((a.y===b.y && b.x===c.x && c.y===d.y && d.x===a.x)
            || (a.x===b.x && b.y===c.y && c.x===d.x && d.y===a.y))) return null;
    const left=Math.min(a.x,c.x), right=Math.max(a.x,c.x);
    const top=Math.min(a.y,c.y), bottom=Math.max(a.y,c.y);
    // Keep unusual numeric ranges on the existing general path.
    if (!(right-left>=1e-6 && bottom-top>=1e-6)
            || Math.max(Math.abs(left),Math.abs(right),Math.abs(top),Math.abs(bottom))>67108864) return null;
    return {left,right,top,bottom};
}
// Intersect convex painted quadrilaterals, not just their vertical extents.
// Clipping may leave a polygon with more than four vertices. Mirrored
// transforms reverse the winding, so determine the interior per clip.
function clipPolygon(points, quad) {
    const box=axisRect(points), clip=box && axisRect(quad);
    if (clip) {
        const left=Math.max(box.left,clip.left), right=Math.min(box.right,clip.right);
        const top=Math.max(box.top,clip.top), bottom=Math.min(box.bottom,clip.bottom);
        // A shared edge or point is not a visible focus target.
        if (left>=right || top>=bottom) return [];
        if (left===box.left && right===box.right && top===box.top && bottom===box.bottom)
            return points;
        return [{x:left,y:top},{x:right,y:top},{x:right,y:bottom},{x:left,y:bottom}];
    }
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
function visibleBounds(item, canvas, left, right, localRect) {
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
        // A contained polygon is unchanged by either horizontal plane.
        // Keep the ancestor polygon algorithm independent of this fast path.
        let inside=true;
        for (const p of points) {
            if (!(p.x>=left && p.x<=right)) { inside=false; break; }
        }
        if (!inside) {
            points=clipX(clipX(points,left,1),right,-1);
            if(points.length<3 || !signedArea(points)) return null;
        }
    }
    let top=Infinity, bottom=-Infinity;
    for (const p of points) {
        top=Math.min(top,p.y); bottom=Math.max(bottom,p.y);
    }
    return ancestor===canvas && Number.isFinite(top) && Number.isFinite(bottom)
        && bottom>top ? {top,bottom} : null;
}

// Explicit editing may reveal the insertion caret inside a tall editor.
// Use the real painted caret, never change editor scroll position or text.
function editBounds(item, canvas, left, right) {
    if (!item) return null;
    const cursor=item.cursorRectangle;
    return cursor ? visibleBounds(item,canvas,left,right,cursor) || visibleBounds(item,canvas,left,right)
                  : visibleBounds(item,canvas,left,right);
}

// Use the whole painted control when it fits; only a tall editor needs a
// caret-sized target. Both scroll containers use the same horizontal clip
// and padding budget as reveal(), including narrow/transient viewports.
function readingBounds(item, canvas, left, right, height, padding, editing) {
    if (!Number.isFinite(height) || height <= 0) return null;
    const full = visibleBounds(item,canvas,left,right);
    const inset = clamp(Number.isFinite(padding)?padding:0,0,height/4);
    return editing && full && full.bottom-full.top>height-2*inset
        ? editBounds(item,canvas,left,right) : full;
}
