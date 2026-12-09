// SPDX-License-Identifier: MIT
// Independent reference: SegmentGeometry.js at 16a4d8c568bd56edc8df0052e80f53591b2b710f.
// Only the original contact-transform oracle is kept here.
function capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,dx,dy) {
    const R=Math.min(width,height)/2,r=Math.min(pillWidth,pillHeight)/2;
    const room=R-r*sx*fit;
    if(room<0)return false;
    const x=Math.max(0,Math.abs(cx+dx-width/2)+(pillWidth/2-r)*sx*fit-(width/2-R));
    const y=Math.max(0,Math.abs(cy+dy-height/2)+(pillHeight/2-r)*fit/sx-(height/2-R));
    return x*x+y*y<=room*room+1e-10;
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
        let lo=0,hi=1;
        for(let i=0;i<12;++i) {
            const mid=(lo+hi)/2;
            if(capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,x*mid,y*mid))lo=mid;
            else hi=mid;
        }
        x*=lo;y*=lo;
    }
    return {x:x,y:y,scaleX:scaleX,scaleY:scaleY};
}
module.exports={pullPose};
