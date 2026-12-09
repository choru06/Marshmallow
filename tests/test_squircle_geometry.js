// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/SquircleSurface.qml"),"utf8");

// Evaluate only arithmetic expressions in the actual production path.
function segments(w,h,r,inset) {
    const surface={r,edgeLeft:inset,edgeTop:inset,edgeRight:w-inset,edgeBottom:h-inset};
    const value = expression => {
        assert.ok(/^[\w. +*\-]+$/.test(expression));
        return Function("surface","return "+expression)(surface);
    };
    const parse = (body,name) => value(body.match(new RegExp("\\b"+name+":\\s*([^;\\n}]+)"))[1].trim());
    let p=[parse(source,"startX"),parse(source,"startY")];
    return [...source.matchAll(/Path(Line|Cubic)\s*\{([^}]+)\}/g)].map(([,kind,body])=>{
        const end=[parse(body,"x"),parse(body,"y")];
        const pts=kind==="Cubic"?[p,[parse(body,"control1X"),parse(body,"control1Y")],
            [parse(body,"control2X"),parse(body,"control2Y")],end]:[p,end];
        p=end; return pts;
    });
}
const sub=(a,b)=>[a[0]-b[0],a[1]-b[1]];
const mul=(a,s)=>a.map(x=>x*s);
const add=(a,b)=>[a[0]+b[0],a[1]+b[1]];
const cross=(a,b)=>a[0]*b[1]-a[1]*b[0];
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1];
const norm=a=>Math.hypot(...a);
function velocity(p,t) {
    return add(add(mul(sub(p[1],p[0]),3*(1-t)**2),mul(sub(p[2],p[1]),6*t*(1-t))),
        mul(sub(p[3],p[2]),3*t*t));
}
function acceleration(p,t) {
    return add(mul(add(sub(p[2],p[1]),sub(p[0],p[1])),6*(1-t)),
        mul(add(sub(p[3],p[2]),sub(p[1],p[2])),6*t));
}
function curvature(p,t) {
    const v=velocity(p,t);return cross(v,acceleration(p,t))/norm(v)**3;
}
function point(p,t) {
    return add(add(mul(p[0],(1-t)**3),mul(p[1],3*t*(1-t)**2)),
        add(mul(p[2],3*t*t*(1-t)),mul(p[3],t**3)));
}
test("all four production corners are G2 at the diagonal and flat at the straight edges",()=>{
    for(const [w,h,stroke,r] of [[168,96,0,14],[168,96,2,14],[54,54,4,25],[1,1,0,.5],[300,48,6,21]]) {
        const path=segments(w,h,r,stroke/2);
        assert.equal(path.length,12);
        for(let i=0;i<12;i+=3) {
            const line=path[i], a=path[i+1], b=path[i+2], following=path[(i+3)%12];
            const va=velocity(a,1), vb=velocity(b,0);
            assert.ok(norm(sub(va,vb)) < 1e-10,"diagonal tangent discontinuity");
            assert.ok(Math.abs(curvature(a,1)-curvature(b,0))<1e-9,"diagonal curvature discontinuity");
            assert.ok(Math.abs(curvature(a,0))<1e-9);
            assert.ok(Math.abs(curvature(b,1))<1e-9);
            const before=sub(line[1],line[0]),after=sub(following[1],following[0]);
            for(const [d,v] of [[before,velocity(a,0)],[after,velocity(b,1)]]) {
                assert.ok(Math.abs(cross(d,v))<1e-9);
                assert.ok(dot(d,v)>=0);
            }
        }
    }
});
test("the contour is convex, contained and closes even at maximum radius",()=>{
    for(const w of [1,14,48,96,168,320])
    for(const h of [1,14,48,96,168])
    for(const stroke of [0,Math.min(w,h)/4,Math.min(w,h)/2])
    for(const factor of [.01,.5,1]) {
        const inset=stroke/2, r=(Math.min(w,h)-stroke)/2*factor;
        const path=segments(w,h,r,inset);
        assert.ok(norm(sub(path[0][0],path.at(-1).at(-1)))<1e-10);
        for(const p of path.filter(p=>p.length===4))for(let n=0;n<=50;n++) {
            const t=n/50,[x,y]=point(p,t);
            assert.ok(x>=inset-1e-9 && x<=w-inset+1e-9 && y>=inset-1e-9 && y<=h-inset+1e-9);
            assert.ok(norm(velocity(p,t))>0);
            assert.ok(curvature(p,t)>=-1e-9);
        }
    }
});
