// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("SegmentGeometry.js");
test("logical positions and area stay bounded in LTR and RTL",()=>{
    for (const count of [1,2,3,7,16]) for(const width of [0,24,48,320,1024])
        for(let i=0;i<=500;++i) for(const stretch of [0,.01,.035,.2]) {
            const index=(count+1)*i/500-1;
            const a=G.pose(index,count,width,stretch,false), b=G.pose(index,count,width,stretch,true);
            const size=Math.max(0,width/count-8);
            for(const p of [a,b]){
                assert.ok(Number.isFinite(p.x));
                assert.ok(Math.abs(p.scaleX*p.scaleY-1)<1e-12);
                assert.ok(p.x+size/2-size*p.scaleX/2>=-1e-9);
                assert.ok(p.x+size/2+size*p.scaleX/2<=width+1e-9);
            }
            assert.ok(Math.abs(a.x+b.x+size-width)<1e-9);
        }
});
test("keyboard wrapping is safe for empty and arbitrary signed indices",()=>{
    assert.equal(G.wrap(0,0),-1);
    assert.equal(G.wrap(1.5,3),-1);
    for(let n=1;n<=20;++n) for(let i=-100;i<=100;++i){
        const v=G.wrap(i,n);
        assert.ok(v>=0&&v<n);
        assert.equal((i-v)%n || 0,0);
    }
});

test("invalid or empty inputs never produce a non-finite transform or phantom index", () => {
    for (const count of [0,-1,NaN,Infinity,1.5,"3",Number.MAX_SAFE_INTEGER+1]) {
        assert.equal(G.wrap(0,count),-1);
        for (const width of [0,48,320,NaN,Infinity])
            for (const mirrored of [false,true])
                assert.deepEqual(JSON.parse(JSON.stringify(G.pose(0,count,width,.035,mirrored))),
                    {x:0,scaleX:1,scaleY:1});
    }
    for (const width of [0,-1,NaN,Infinity]) {
        const p=G.pose(1,3,width,.035,false);
        assert.equal(p.x,0); assert.equal(p.scaleX,1); assert.equal(p.scaleY,1);
    }
    assert.equal(G.wrap(Number.MAX_SAFE_INTEGER+1,3),-1);
    assert.equal(G.wrap(Number.MAX_SAFE_INTEGER-1,Number.MAX_SAFE_INTEGER),Number.MAX_SAFE_INTEGER-1);
    assert.equal(G.wrap(-1,Number.MAX_SAFE_INTEGER),Number.MAX_SAFE_INTEGER-1);
});

test("combined stretch and contact follow stay inside the track", () => {
    for (const count of [1,2,3,7]) for (const width of [48,144,400,1024])
    for (const height of [12,48,80]) for (const rtl of [false,true])
    for (let i=0;i<=80;i++) for (const distance of [0,.25,.75,1,2])
    for (const [dx,dy] of [[-6,-6],[6,6],[-6,6],[6,-6],[0,0]]) {
        const p=G.pose((count-1)*i/80,count,width,.035,rtl);
        const w=Math.max(0,width/count-8), h=height-8;
        const offset=G.pullPose(p,width,height,w,h,distance,dx,dy);
        const cx=p.x+w/2+offset.x, cy=height/2+offset.y;
        assert.ok(cx-w*offset.scaleX/2>=-1e-9 && cx+w*offset.scaleX/2<=width+1e-9);
        assert.ok(cy-h*offset.scaleY/2>=-1e-9 && cy+h*offset.scaleY/2<=height+1e-9);
        assert.ok(Math.abs(offset.x)<=Math.abs(dx) && Math.abs(offset.y)<=Math.abs(dy));
        if(distance>=1) assert.ok(offset.x===0 && offset.y===0);
    }
    const p=G.pose(0,3,300,.035,false);
    assert.equal(G.pullPose(p,300,48,92,40,0,-6,0).x,-4);
    assert.equal(G.pullPose(p,300,48,92,40,0,0,6).y,4);
    assert.equal(G.pullPose(p,300,48,92,40,0,NaN,6).y,0);
});

test("rounded contour contains the transformed perimeter, not only its bounding box", () => {
    const eps=1e-7;
    for(const count of [1,2,3,7]) for(const width of [48,100,400,1024])
    for(const height of [12,48,80]) for(const rtl of [false,true])
    for(let i=0;i<=20;i++) for(const [dx,dy] of [[-6,-6],[6,6],[-6,6],[6,-6],[0,0]]) {
        const w=Math.max(0,width/count-8),h=height-8;
        if(w<=0||h<=0)continue;
        const p=G.pose((count-1)*i/20,count,width,.035,rtl);
        const o=G.pullPose(p,width,height,w,h,0,dx,dy);
        assert.ok(o.scaleX>0&&o.scaleY>0&&o.scaleX*o.scaleY<=1+eps);
        assert.ok(o.scaleX<=p.scaleX+eps);
        if(width>=height*count)assert.ok(Math.abs(o.scaleX*o.scaleY-1)<1e-12);
        const R=Math.min(width,height)/2,r=Math.min(w,h)/2;
        for(let k=0;k<48;k++) {
            const theta=k*2*Math.PI/48,c=Math.cos(theta),s=Math.sin(theta);
            const x=p.x+w/2+o.x+(Math.sign(c)*(w/2-r)+r*c)*o.scaleX;
            const y=height/2+o.y+(Math.sign(s)*(h/2-r)+r*s)*o.scaleY;
            const a=Math.max(0,Math.abs(x-width/2)-(width/2-R));
            const b=Math.max(0,Math.abs(y-height/2)-(height/2-R));
            assert.ok(a*a+b*b<=R*R+eps,JSON.stringify({width,height,count,i,dx,dy,k,o}));
        }
    }
    const p=G.pose(0,3,300,.035,false);
    const o=G.pullPose(p,300,48,92,40,0,-6,-6);
    assert.ok(Math.hypot(o.x,o.y)<=4+eps);
    assert.ok(Math.hypot(o.x,o.y)>3.99);
});
