// SPDX-License-Identifier: MIT
.pragma library
function pose(index, count, width, stretch, mirrored) {
    // Empty or invalid input must not paint a phantom selection, and no
    // non-finite value may be passed to QML transforms.
    if (!Number.isSafeInteger(count) || count <= 0 || !Number.isFinite(width) || width <= 0)
        return {x: 0, scaleX: 1, scaleY: 1};
    const slot = width / count;
    const size = Math.max(0, slot-8);
    const logical = Math.max(0, Math.min(count-1, Number.isFinite(index)?index:0));
    const physical = mirrored ? Math.max(0,count-1)-logical : logical;
    const x = physical*slot+Math.min(4,slot/2);
    const f = logical-Math.floor(logical);
    const amount = Math.min(0.12,Math.max(0,Number.isFinite(stretch)?stretch*4:0))*4*f*(1-f);
    const center = x+size/2;
    const limit = size>0 ? 2*Math.min(center,width-center)/size : 1;
    const sx = Math.max(1,Math.min(1+amount,limit));
    return {x:x,scaleX:sx,scaleY:1/sx};
}
function wrap(index,count) {
    if (!Number.isSafeInteger(count) || count <= 0 || !Number.isSafeInteger(index)) return -1;
    const remainder = index % count;
    return remainder < 0 ? remainder + count : remainder || 0;
}

// A rounded rectangle is a central rectangle dilated by a disk. After
// affine stretch that disk becomes an ellipse. Its circumscribed disk gives
// conservative contour containment without a mask or sampled pixels.
function capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,dx,dy) {
    const R=Math.min(width,height)/2,r=Math.min(pillWidth,pillHeight)/2;
    const room=R-r*sx*fit;
    if(room<0)return false;
    const x=Math.max(0,Math.abs(cx+dx-width/2)+(pillWidth/2-r)*sx*fit-(width/2-R));
    const y=Math.max(0,Math.abs(cy+dy-height/2)+(pillHeight/2-r)*fit/sx-(height/2-R));
    return x*x+y*y<=room*room+1e-10;
}

/* Ray projection adapted from three.js Ray.intersectSphere.
 * https://github.com/mrdoob/three.js/blob/0af9729d0c143a86a1d725d6e2c3ad83301f3f34/src/math/Ray.js
 * Changes: scalar 2D non-unit ray, rounded-rectangle branch selection,
 * original 12-step quantization and fit-predicate verification/fallback.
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
// The endpoint selects one linear branch of the rounded-rectangle distance.
// Project the ray onto the circle as in three.js Ray.intersectSphere; the
// candidate is only a guess until the original quantized cell is checked.
function contactCell(cx,cy,width,height,pillWidth,pillHeight,sx,fit,x,y) {
    const R=Math.min(width,height)/2,r=Math.min(pillWidth,pillHeight)/2;
    const room=R-r*sx*fit;
    if(room<0 || !capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,0,0))return -1;
    const hx=width/2-R-(pillWidth/2-r)*sx*fit;
    const hy=height/2-R-(pillHeight/2-r)*fit/sx;
    const px=cx-width/2,py=cy-height/2;
    const ex=px+x,ey=py+y,signX=ex<0?-1:1,signY=ey<0?-1:1;
    const activeX=Math.abs(ex)>hx,activeY=Math.abs(ey)>hy;
    const ax=activeX?signX*px-hx:0,ay=activeY?signY*py-hy:0;
    const vx=activeX?signX*x:0,vy=activeY?signY*y:0;
    const q=vx*vx+vy*vy, dot=ax*vx+ay*vy;
    if(!(q>0))return -1;
    const tca=-dot/q,d2=ax*ax+ay*ay-dot*dot/q;
    const root=tca+Math.sqrt((room*room+1e-10-d2)/q);
    if(!(root>=0&&root<=1))return -1;
    const cell=Math.min(4095,Math.floor(root*4096)),lo=cell/4096,hi=(cell+1)/4096;
    // The feasible set along a segment from a fitting origin is convex.
    // This also rejects a guessed root from a different piece of the contour.
    return capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,x*lo,y*lo)
        && !capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,x*hi,y*hi)?lo:-1;
}

// Constrain the complete painted shape. Preserve area where the normal rest
// capsule fits; exceptionally tall, narrow tracks may need a smaller rest
// silhouette. Restrict only paint, never the choice or the input plane.
function pullPose(pose,width,height,pillWidth,pillHeight,distance,dx,dy) {
    const neutral={x:0,y:0,scaleX:1,scaleY:1};
    if(!pose || ![pose.x,pose.scaleX,pose.scaleY,width,height,pillWidth,pillHeight,distance,dx,dy].every(Number.isFinite)
        || width<=0 || height<=0 || pillWidth<=0 || pillHeight<=0 || pose.scaleX<1 || pose.scaleY<=0)
        return neutral;
    const cx=pose.x+pillWidth/2,cy=height/2;
    let fit=1,sx=pose.scaleX;
    // Each bounded search is used only when the unconstrained result fails.
    if(!capsuleFits(cx,cy,width,height,pillWidth,pillHeight,1,1,0,0)) {
        let lo=0,hi=1;
        for(let i=0;i<12;++i) {
            const mid=(lo+hi)/2;
            if(capsuleFits(cx,cy,width,height,pillWidth,pillHeight,1,mid,0,0))lo=mid;
            else hi=mid;
        }
        fit=lo;
    }
    if(!capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,0,0)) {
        let lo=1,hi=sx;
        for(let i=0;i<12;++i) {
            const mid=(lo+hi)/2;
            if(capsuleFits(cx,cy,width,height,pillWidth,pillHeight,mid,fit,0,0))lo=mid;
            else hi=mid;
        }
        sx=lo;
    }
    const weight=Math.max(0,1-Math.abs(distance));
    const scaleX=sx*fit,scaleY=fit/sx;
    const rx=pillWidth*scaleX/2,ry=pillHeight*scaleY/2;
    let x=Math.max(-Math.max(0,cx-rx),Math.min(Math.max(0,width-cx-rx),dx*weight));
    let y=Math.max(-Math.max(0,cy-ry),Math.min(Math.max(0,height-cy-ry),dy*weight));
    if((x!==0||y!==0)&&!capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,x,y)) {
        let lo=contactCell(cx,cy,width,height,pillWidth,pillHeight,sx,fit,x,y);
        if(lo<0) {
            lo=0;
            let hi=1;
            for(let i=0;i<12;++i) {
                const mid=(lo+hi)/2;
                if(capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,x*mid,y*mid))lo=mid;
                else hi=mid;
            }
        }
        x*=lo;y*=lo;
    }
    return {x:x,y:y,scaleX:scaleX,scaleY:scaleY};
}

// Snapshot the semantic choice, not just its row number. A replacement model
// or retired presentation cannot be authorized by an earlier contact/focus.
function choiceIntent(revision, index, data) {
    if (!Number.isSafeInteger(index) || index < 0 || !data || data.length < 2)
        return null;
    return {revision: revision, index: index, value: data[0], label: data[1]};
}
function matchesChoice(intent, revision, index, data, presented) {
    return presented === true && !!intent && intent.revision === revision
        && intent.index === index && !!data && data.length >= 2
        && intent.value === data[0] && intent.label === data[1];
}
