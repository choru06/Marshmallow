// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/motion.js"),"utf8");
const Motion = new Function(source.replace(/^\s*\.pragma library\s*$/m,"")+
    "\nreturn {rippleGeometry};")();

// Independent closest-boundary oracle: enumerate straight segments and
// quadrant arcs, rather than reusing the production signed distance.
function boundary(w,h,r,x,y) {
    const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
    let result=Infinity;
    for(const yy of [0,h])result=Math.min(result,Math.hypot(x-clamp(x,r,w-r),y-yy));
    for(const xx of [0,w])result=Math.min(result,Math.hypot(x-xx,y-clamp(y,r,h-r)));
    for(const [cx,cy,start] of [[w-r,h-r,0],[r,h-r,Math.PI/2],[r,r,Math.PI],[w-r,r,3*Math.PI/2]]) {
        let angle=Math.atan2(y-cy,x-cx);
        if(angle<0)angle+=2*Math.PI;
        const candidates=[start,start+Math.PI/2];
        if(angle>=start&&angle<=start+Math.PI/2)candidates.push(angle);
        for(const a of candidates)result=Math.min(result,Math.hypot(x-cx-r*Math.cos(a),y-cy-r*Math.sin(a)));
    }
    return result;
}
function contained(w,h,r,x,y) {
    if(x < -1e-8 || x > w+1e-8 || y < -1e-8 || y > h+1e-8)return false;
    // Test the corner disk only in its own corner quadrant.
    for(const cx of [r,w-r])for(const cy of [r,h-r]){
        const onX=cx===r?x<r:x>w-r, onY=cy===r?y<r:y>h-r;
        if(onX&&onY&&Math.hypot(x-cx,y-cy)>r+1e-8)return false;
    }
    // A capsule can have coincident corner centres; use the distance to
    // its straight core to cover those degenerate quarter-circle cases.
    const dx=x-Math.max(r,Math.min(w-r,x)),dy=y-Math.max(r,Math.min(h-r,y));
    return Math.hypot(dx,dy)<=r+1e-8;
}
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-7,a+" != "+b);
test("a centered ripple uses the true maximum radius independent of corner curvature",()=>{
    for(const [w,h] of [[48,48],[180,48],[48,180],[320,96],[12,12],[3,5]]){
        for(const r of [0,1,4,12,24,96]){
            const pose=Motion.rippleGeometry(w,h,r,.5,.5,1,1);
            close(pose.x,w/2);close(pose.y,h/2);
            close(pose.radius,Math.max(0,Math.min(w,h)/2-2));
        }
    }
});
test("the radius is the exact distance to the nearest boundary minus the safety margin",()=>{
    for(const [w,h] of [[12,12],[48,48],[180,48],[48,180],[320,96],[6,80],[3,5],[1,1]])
    for(const radius of [0,1,4,12,24,200])
    for(let ix=0;ix<=10;ix++)for(let iy=0;iy<=10;iy++){
        const r=Math.min(radius,w/2,h/2),x=ix/10,y=iy/10;
        const p=Motion.rippleGeometry(w,h,radius,x,y,1,1);
        assert.ok(contained(w,h,r,p.x,p.y));
        const depth=boundary(w,h,r,p.x,p.y);
        close(p.radius,Math.max(0,depth-2));
        const expected=Math.max(0,Math.min(Math.min(w,h)/2-2,Math.min(10,Math.min(w,h)*.12)));
        assert.ok(p.radius+1e-7>=expected);
        if(p.radius>0)for(let i=0;i<72;i++){
            const a=i*Math.PI/36;
            assert.ok(contained(w,h,r,p.x+(p.radius+2)*Math.cos(a),p.y+(p.radius+2)*Math.sin(a)));
        }
        const q=Motion.rippleGeometry(w,h,radius,1-x,1-y,1,1);
        close(p.x+q.x,w);close(p.y+q.y,h);close(p.radius,q.radius);
    }
});
test("the contact stays fixed whenever a visible ring already fits, otherwise moves the minimum distance",()=>{
    for(const [w,h,r] of [[180,48,24],[48,48,24],[320,96,24],[48,180,18],[12,12,2],[3,5,1]])
    for(let ix=0;ix<=10;ix++)for(let iy=0;iy<=10;iy++){
        const corner=Math.min(r,w/2,h/2),x=w*ix/10,y=h*iy/10;
        const d=Math.min(Math.min(w,h)/2,2+Math.min(10,Math.min(w,h)*.12));
        const innerW=w-2*d,innerH=h-2*d,innerR=Math.max(0,corner-d);
        const p=Motion.rippleGeometry(w,h,r,ix/10,iy/10,1,1);
        assert.ok(contained(innerW,innerH,innerR,p.x-d,p.y-d));
        if(contained(innerW,innerH,innerR,x-d,y-d)){
            close(p.x,x);close(p.y,y);
        }else{
            close(Math.hypot(p.x-x,p.y-y),boundary(innerW,innerH,innerR,x-d,y-d));
        }
    }
});
test("phase expands continuously without moving the contact or escaping the envelope",()=>{
    for(const w of [0,1,12,48,320])for(const h of [0,1,48,96])
    for(const x of [-1,0,.15,.5,1,2,NaN])for(const y of [0,.5,1,NaN]){
        const full=Motion.rippleGeometry(w,h,24,x,y,1,1);
        let previous=0;
        for(let i=0;i<=100;i++){
            const p=Motion.rippleGeometry(w,h,24,x,y,i/100,1);
            close(p.x,full.x);close(p.y,full.y);
            assert.ok(p.radius>=previous-1e-9&&p.radius<=full.radius+1e-9);
            assert.ok(p.opacity>=0&&p.opacity<=.34);
            previous=p.radius;
        }
    }
    for(const bad of [NaN,Infinity,-1,undefined]){
        const p=Motion.rippleGeometry(bad,bad,bad,bad,bad,bad,bad);
        assert.ok(Object.values(p).every(Number.isFinite));assert.equal(p.radius,0);
    }
});
