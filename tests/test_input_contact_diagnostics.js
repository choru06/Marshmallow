// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/InputCheckLogic.js"),"utf8").replace(/^\.pragma library\s*$/m,"");
const L=new Function(source+"\nreturn {freshTouch,clearTouch,touchPhase,observePen,deviceSummary};")();
const p=(pointId,x=0,y=0)=>({pointId,x,y});
test("only current down owns motion/release; cancellation never fabricates release",()=>{
    let s=L.freshTouch();
    assert.equal(L.touchPhase(s,"move",[p(1,100,100)]),s);
    assert.equal(L.touchPhase(s,"up",[p(1)]),s);
    s=L.touchPhase(s,"down",[p(1),p(2,20,30)]);
    assert.equal(s.peak,2);
    assert.deepEqual(s.seen,["contact","multi"]);
    assert.equal(L.touchPhase(s,"down",[p(1,99,99)]),s);
    s=L.touchPhase(s,"move",[p(1,3,4)]);
    assert.deepEqual(s.seen,["contact","multi"]);
    s=L.touchPhase(s,"move",[p(1,8,0)]);
    assert.deepEqual(s.seen,["contact","motion","multi"]);
    s=L.touchPhase(s,"cancel",[]);
    assert.equal(s.contacts.length,0);
    assert.equal(L.touchPhase(s,"up",[p(1),p(2)]),s);
    assert.ok(!s.seen.includes("release"));
    s=L.touchPhase(s,"down",[p(1)]);
    s=L.touchPhase(s,"up",[p(1,NaN,Infinity)]);
    assert.deepEqual(s.seen,["contact","motion","release","multi"]);
});
test("bounded touch slots, invalid samples and repeated reset",()=>{
    let s=L.freshTouch();
    s=L.touchPhase(s,"down",Array.from({length:20},(_,i)=>p(i)));
    assert.equal(s.contacts.length,10);
    assert.equal(s.peak,10);
    for (const bad of [p(-1),p(NaN),p(1.1),p(22,NaN),p(23,Infinity),null])
        assert.equal(L.touchPhase(s,"down",[bad]),s);
    s=L.clearTouch(s);
    assert.equal(s.contacts.length,0);
    assert.equal(L.clearTouch(s),s);
    assert.equal(L.touchPhase(s,"move",[p(1,99,99)]),s);
    assert.equal(L.touchPhase(s,"up",[p(1)]),s);
    s=L.freshTouch();
    assert.deepEqual(L.deviceSummary(s,[]),{touch:{seen:0,total:4,peak:0},pen:{seen:0,total:3}});
});
test("pen results are fixed flags; pressure does not imply hardware capability",()=>{
    let seen=[];
    for(const invalid of [undefined,null,"0.5",NaN,Infinity,-1,1.1])
        assert.deepEqual(L.observePen(seen,"contact",invalid),["contact"]);
    assert.equal(L.observePen(seen,"mouse",0.5),seen);
    seen=L.observePen(seen,"hover",null);
    seen=L.observePen(seen,"contact",0);
    assert.deepEqual(seen,["hover","contact","pressure"]);
    for(let i=0;i<=1000;i++) assert.equal(L.observePen(seen,"contact",i/1000),seen);
    let s=L.touchPhase(L.freshTouch(),"down",[p(99999,12345,54321)]);
    const report=JSON.stringify(L.deviceSummary(s,seen));
    for(const value of ["99999","12345","54321","startX","contacts","pressure","hover"])
        assert.ok(!report.includes(value));
});
test("randomized touch ownership and count-only invariants across 65,536 transitions",()=>{
    let seed=0x12345678;
    const rand=n=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)%n;};
    let transitions=0;
    for(let run=0;run<128;run++){
        let s=L.freshTouch(), held=new Set(), peak=0;
        let flags=new Set();
        for(let i=0;i<512;i++){
            const phase=["down","move","up","cancel","reset"][rand(5)], id=rand(16);
            const x=rand(100),y=rand(100);
            if(phase==="reset"){s=L.freshTouch();held.clear();peak=0;flags.clear();}
            else {
                if(phase==="cancel")held.clear();
                if(phase==="down"&&!held.has(id)&&held.size<10){held.add(id);flags.add("contact");peak=Math.max(peak,held.size);if(held.size>=2)flags.add("multi");}
                if(phase==="up"&&held.delete(id))flags.add("release");
                s=L.touchPhase(s,phase,[p(id,x,y)]);
            }
            assert.deepEqual(s.contacts.map(c=>c.id).sort((a,b)=>a-b),[...held].sort((a,b)=>a-b));
            assert.equal(s.peak,peak);
            for(const flag of ["contact","multi","release"])assert.equal(s.seen.includes(flag),flags.has(flag));
            assert.equal(s.contacts.length<=10,true);
            transitions++;
        }
    }
    assert.equal(transitions,65536);
});
