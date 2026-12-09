// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/LevelGeometry.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, "");
const G = new Function(source + "\nreturn {wheelStream,steppedValue,rememberWrite,observationKind};")();
const sample = (r, c, aX=0,aY=0,pX=0,pY=0,inv=false,contact=false) =>
    G.wheelStream(r,c,aX,aY,pX,pY,inv,contact);
test("angle and pixel units accumulate independently and exactly", () => {
    let s = {remainder:0,channel:""};
    for(let i=0;i<6;i++) {
        s=sample(s.remainder,s.channel,0,20);
        assert.equal(s.steps,i===5?1:0);
    }
    assert.equal(s.remainder,0);
    s=sample(100,"angle:y:normal",0,120,0,10);
    assert.deepEqual(s,{steps:0,remainder:10,channel:"pixel:y:normal"});
    s=sample(s.remainder,s.channel,0,120,0,30);
    assert.equal(s.steps,1);
    assert.equal(s.remainder,0);
});
test("pixel vector wins, dominant axis and inversion own the remainder",()=>{
    assert.deepEqual(sample(0,"",0,120,30,1),{steps:0,remainder:30,channel:"pixel:x:normal"});
    assert.deepEqual(sample(30,"pixel:x:normal",0,0,0,10),{steps:0,remainder:10,channel:"pixel:y:normal"});
    assert.deepEqual(sample(30,"pixel:y:normal",0,0,0,10,true),{steps:0,remainder:-10,channel:"pixel:y:inverse"});
    assert.deepEqual(sample(0,"",120,120),{steps:1,remainder:0,channel:"angle:y:normal"});
});
test("reversal, cancellation, invalid values and excessive events discard debt",()=>{
    assert.equal(sample(100,"angle:y:normal",0,-20).remainder,-20);
    for(const s of [sample(30,"pixel:y:normal"),sample(30,"pixel:y:normal",0,0,0,10,false,true),
        sample(30,"pixel:y:normal",0,NaN,0,10),sample(30,"pixel:y:normal",0,0,0,0.5)])
        assert.deepEqual(s,{steps:0,remainder:0,channel:""});
    assert.deepEqual(sample(39,"pixel:y:normal",0,0,0,10000),{steps:8,remainder:0,channel:"pixel:y:normal"});
});
test("step origin, bounds and echo deduplication",()=>{
    assert.equal(G.steppedValue(13,1,3,98,10),23);
    assert.equal(G.steppedValue(13,-2,3,98,10),3);
    assert.equal(G.steppedValue(93,1,3,98,10),98);
    assert.equal(G.steppedValue(30,1,0,100,0),30);
    let pending=[];
    for(let i=0;i<10000;i++) pending=G.rememberWrite(pending,i%101);
    assert.equal(pending.length,101);
    assert.equal(G.observationKind(30,31,pending),"ack");
    assert.equal(G.observationKind(10,31,pending),"stale");
});
test("65536 deterministic wheel samples conserve each valid stream",()=>{
    let rng=0x1a2b3c4d;
    const rand=n=>{rng=(Math.imul(rng,1664525)+1013904223)>>>0;return rng%n;};
    let r=0,c="";
    for(let i=0;i<65536;i++){
        const pixel=rand(2)===0, horizontal=rand(3)===0, inv=rand(7)===0;
        const d=rand(241)-120;
        const limit=pixel?40:120, signed=inv?-d:d;
        const key=(pixel?"pixel":"angle")+":"+(horizontal?"x":"y")+":"+(inv?"inverse":"normal");
        const s=sample(r,c,pixel?0:horizontal?d:0,pixel?0:horizontal?0:d,
            pixel&&horizontal?d:0,pixel&&!horizontal?d:0,inv);
        if(d===0){assert.deepEqual(s,{steps:0,remainder:0,channel:""});}
        else{
            const carry=c===key && Math.sign(r)===Math.sign(signed)?r:0;
            const sum=carry+signed;
            assert.equal(s.channel,key);
            assert.equal(s.steps*limit+s.remainder,sum);
            assert.ok(Math.abs(s.remainder)<limit);
            assert.ok(Math.abs(s.steps)<=8);
        }
        r=s.remainder;c=s.channel;
    }
});

test("hard endpoints discard outward angle and pixel debt without swallowing inward intent",()=>{
    const empty={steps:0,remainder:0,channel:""};
    for(const atMax of [false,true]) for(const pixel of [false,true])
    for(const horizontal of [false,true]) for(const inv of [false,true]) {
        const sign=atMax?1:-1, limit=pixel?40:120;
        const key=(pixel?"pixel":"angle")+":"+(horizontal?"x":"y")+":"+(inv?"inverse":"normal");
        const emit=(r,c,delta,atEnd)=>{
            const d=inv?-delta:delta;
            return G.wheelStream(r,c,!pixel&&horizontal?d:0,!pixel&&!horizontal?d:0,
                pixel&&horizontal?d:0,pixel&&!horizontal?d:0,inv,false,atEnd&&!atMax,atEnd&&atMax);
        };
        const blocked=emit(sign*(limit-1),key,sign*1,true);
        assert.deepEqual(blocked,empty);
        assert.deepEqual(emit(0,"",sign*(limit-1),true),empty);
        assert.deepEqual(emit(0,"",sign*limit,true),empty);
        // An external level change does not resurrect motion at the old endpoint.
        const fresh=emit(blocked.remainder,blocked.channel,sign*1,false);
        assert.equal(fresh.steps,0);
        assert.equal(fresh.remainder,sign);
        const inward=emit(0,"",-sign*(limit-1),true);
        assert.equal(inward.steps,0);
        assert.equal(inward.remainder,-sign*(limit-1));
        assert.equal(emit(inward.remainder,inward.channel,-sign,true).steps,-sign);
    }
});
