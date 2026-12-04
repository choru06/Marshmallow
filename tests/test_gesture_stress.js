// SPDX-License-Identifier: MIT
// Deterministic event sequences, using the production QML JavaScript.
// No device events are synthesized outside Qt; these are state-machine tests.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/gesture.js"),"utf8");
const G = new Function(source.replace(/^\.pragma library\s*/,"")+"\nreturn {pairIdle,pairBlocked,pairUpdate,tripleUpdate};")();

function exercise(seed,count,iterations) {
    const update=count===2?G.pairUpdate:G.tripleUpdate;
    const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296};
    const shuffle=points=>points.map(p=>({p,key:random()})).sort((a,b)=>a.key-b.key).map(x=>x.p);
    let sessions=0,events=0,commits=0;
    for(let n=0;n<iterations;n++){
        const sign=random()<0.5?-1:1,kind=n%8;
        const base=Array.from({length:count},(_,i)=>({id:i+100,x:60+i*40,y:100+(i%2)*4}));
        let target=base.map((p,i)=>({...p,x:p.x+(count===2?sign*(i===0?-16:16):sign*64)}));
        // A pair uses relative span: 32px is above the original detent.
        let state=G.pairIdle(),actions=0;
        function step(points,expected){
            state=update(state,shuffle(points));events++;
            assert.ok(Number.isFinite(state.progress),"non-finite progress");
            assert.equal(state.action,expected,"unexpected action");
            if(state.action)actions++;
        }
        for(let i=1;i<=count;i++)step(base.slice(0,i),0);
        step(target,0);
        assert.equal(state.candidate,sign);
        if(kind===0){
            // Full release, shuffled contact delivery.
            step([],sign);
        }else if(kind===1){
            for(let i=count-1;i>=0;i--)step(target.slice(0,i),i===0?sign:0);
        }else if(kind===2){
            step(base,0);assert.equal(state.candidate,0);step([],0);
        }else if(kind===3){
            step([...target,{id:999,x:0,y:0}],0);step([],0);
        }else if(kind===4){
            step([...target.slice(0,count-1),{id:999,x:0,y:0}],0);step([],0);
        }else if(kind===5){
            step(target.slice(0,1),0);
            step(target.slice(1,2),0); // original ID, but already released
            step([],0);
        }else if(kind===6){
            state=G.pairBlocked();step(target,0);step([],0);
        }else {
            step(target.slice(0,count-1),0);step(target,0);step([],0);
        }
        step([],0);
        assert.equal(actions,kind<2?1:0,"double or lost dispatch");
        commits+=actions;sessions++;
    }
    return {sessions,events,commits};
}
test("seeded pair and triple session order/reversal/regrab stress",()=>{
    let totals={sessions:0,events:0,commits:0};
    for(const seed of [1,317,0xdeadbeef,0x12345678])for(const count of [2,3]){
        const result=exercise(seed,count,1000);
        for(const key of Object.keys(totals))totals[key]+=result[key];
    }
    assert.equal(totals.sessions,8000);
    assert.equal(totals.commits,2000);
    console.log("gesture stress",totals);
});
