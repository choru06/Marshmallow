// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ScrollContactLogic.js"),"utf8").replace(/^\.pragma library\s*$/m,"");
const Logic=new Function(source+"\nreturn {fresh,acquire,begin,release,clear};")();
test("duplicate and obsolete releases preserve the exact live state",()=>{
    const a=Logic.acquire(Logic.fresh()),b=Logic.acquire(a.state);
    let s=Logic.begin(b.state);
    s=Logic.release(s,a.token);
    assert.equal(s.locked,true);
    assert.equal(Logic.release(s,a.token),s);
    assert.equal(Logic.release(s,undefined),s);
    s=Logic.clear(s);
    const c=Logic.acquire(s);
    s=Logic.begin(c.state);
    assert.ok(c.token>b.token);
    assert.equal(Logic.release(s,b.token),s);
    assert.equal(Logic.release(s,c.token).locked,false);
});
test("exhaustion fails closed rather than wrapping into a stale lease",()=>{
    const state={next:Number.MAX_SAFE_INTEGER,leases:[],locked:false};
    const result=Logic.acquire(state);
    assert.equal(result.token,0);
    assert.equal(result.state,state);
    assert.equal(Logic.begin(state),state);
    assert.equal(Logic.clear(state),state);
});
test("lease state is atomic across 65,536 seeded transitions",()=>{
    let seed=0x3456789a;
    const rand=n=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)%n;};
    let count=0;
    for(let run=0;run<128;run++){
        let state=Logic.fresh(),held=new Set(),retired=[],locked=false,last=0;
        for(let i=0;i<512;i++){
            switch(rand(5)){
            case 0:{const r=Logic.acquire(state);assert.ok(r.token>last);
                last=r.token;held.add(r.token);state=r.state;break;}
            case 1:state=Logic.begin(state);locked=held.size>0;break;
            case 2:{const choices=[...held];const token=choices[rand(choices.length||1)]||0;
                if(held.delete(token))retired.push(token);if(!held.size)locked=false;
                state=Logic.release(state,token);break;}
            case 3:{const token=retired[rand(retired.length||1)]||0;
                assert.equal(Logic.release(state,token),state);break;}
            case 4:retired.push(...held);held.clear();locked=false;state=Logic.clear(state);break;
            }
            assert.deepEqual(state.leases,[...held]);assert.equal(state.locked,locked);
            assert.ok(!state.locked||state.leases.length>0);count++;
        }
    }
    assert.equal(count,65536);
});
