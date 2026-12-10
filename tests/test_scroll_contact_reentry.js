// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const root = path.join(__dirname, "../companion-shell");
const qml = fs.readFileSync(path.join(root, "ScrollContactLock.qml"), "utf8");
const source = fs.readFileSync(path.join(root, "ScrollContactLogic.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
const Logic = new Function(source + "\nreturn {fresh,acquire,begin,release,clear};")();

// Publish actual production function bodies through synchronous property
// notifications, like QML count/locked bindings. No Qt timing assumption.
function fixture() {
    let state = Logic.fresh();
    const scope = { Logic, presentationActive: true, dragging: false, signals: 0,
        changed: null, delay: { running:false, restart(){this.running=true}, stop(){this.running=false} },
        lockStarted(){scope.signals++} };
    let count=0, locked=false;
    Object.defineProperties(scope, {
        state: {get(){return state}, set(next){const prior=state;state=next;if(scope.changed)scope.changed(prior,next);}},
        count: {get(){return count}, set(next){
            const prior=count; count=next;
            if (prior!==next) { if(scope.onCount)scope.onCount(prior,next); if(scope.countChanged)scope.countChanged(next); }
        }},
        locked: {get(){return locked}, set(next){
            const prior=locked; locked=next;
            if (prior!==next) { if(scope.onLocked)scope.onLocked(prior,next); if(scope.lockedChanged)scope.lockedChanged(next); }
        }}
    });
    Object.defineProperties(scope, {leaseCount:{get:()=>scope.count,set:v=>{scope.count=v}},leaseLocked:{get:()=>scope.locked,set:v=>{scope.locked=v}}});
    const names=["publishState","acquire","beginHold","release","reset"];
    const functions=names.map(name=>{
        const found=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(found,name); return found[0];
    }).join("\n");
    Object.assign(scope,new Function("scope","with(scope){"+functions+"\nreturn {"+names.join(",")+"};}")(scope));
    return scope;
}

test("a retired immediate acquisition cannot lock a replacement delayed contact",()=>{
    const s=fixture(); let replacement=0;
    s.onCount=(prior,next)=>{
        if (!prior && next) {
            s.onCount=null;
            s.reset();
            replacement=s.acquire(false);
        }
    };
    assert.equal(s.acquire(true),0);
    assert.ok(replacement>1);
    assert.deepEqual(s.state.leases,[replacement]);
    assert.equal(s.state.locked,false);
    assert.equal(s.delay.running,true);
    assert.equal(s.signals,0);
    s.beginHold();
    assert.equal(s.signals,1);
    s.release(replacement);
    assert.equal(s.state.locked,false);
});

test("an outer begin cannot announce the replacement lock twice",()=>{
    const s=fixture(); let replacement=0;
    s.onLocked=(prior,next)=>{
        if (!prior && next) {
            s.onLocked=null;
            s.reset();
            replacement=s.acquire(true);
        }
    };
    assert.equal(s.acquire(true),0);
    assert.deepEqual(s.state.leases,[replacement]);
    assert.equal(s.state.locked,true);
    assert.equal(s.signals,1);
    s.release(replacement);
    assert.equal(s.state.locked,false);
});

test("adding a lease within the same lock episode preserves its one announcement",()=>{
    const s=fixture(); let peer=0;
    s.onLocked=(prior,next)=>{
        if (!prior && next) {
            s.onLocked=null;
            peer=s.acquire(false);
        }
    };
    const first=s.acquire(true);
    assert.ok(first>0&&peer>first);
    assert.equal(s.signals,1);
    s.release(first);
    assert.equal(s.state.locked,true);
    s.release(peer);
    assert.equal(s.state.locked,false);
});

test("deactivation during publication returns no token and starts no delay",()=>{
    for(const immediate of [true,false]) {
        const s=fixture();
        s.onCount=(prior,next)=>{
            if (!prior && next) {
                s.onCount=null; s.presentationActive=false; s.reset();
            }
        };
        assert.equal(s.acquire(immediate),0);
        assert.equal(s.state.leases.length,0);
        assert.equal(s.state.locked,false);
        assert.equal(s.delay.running,false);
        assert.equal(s.signals,0);
    }
});

test("release observer may acquire a new locked episode; retiring publication is inert",()=>{
    const s=fixture(); const first=s.acquire(true);
    let next=0;
    s.onCount=(prior,count)=>{if(prior && count===0){s.onCount=null;next=s.acquire(true)}};
    s.release(first);
    assert.ok(next>first);
    assert.equal(s.count,1);
    assert.equal(s.locked,true);
    assert.deepEqual(s.state.leases,[next]);
    assert.equal(s.signals,2);
    s.release(first);
    assert.equal(s.count,1);
    s.release(next);
    assert.equal(s.count,0);
    assert.equal(s.locked,false);
});


test("every observable lock state has at least one contact",()=>{
    const s=fixture();
    const check=()=>assert.ok(!s.locked || s.count>0);
    s.onCount=check;
    s.onLocked=check;
    const first=s.acquire(true);
    const second=s.acquire(false);
    s.release(first);
    s.release(second);
    const third=s.acquire(true);
    assert.ok(third>second);
    s.reset();
    check();
});

test("public count notification can replace an acquisition without a stale locked mirror",()=>{
    const s=fixture(); let replacement=0;
    s.countChanged=count=>{
        if(count===1){s.countChanged=null;s.reset();replacement=s.acquire(false)}
    };
    assert.equal(s.acquire(true),0);
    assert.ok(replacement>0);
    assert.equal(s.count,1);
    assert.equal(s.locked,false);
    assert.equal(s.state.leases[0],replacement);
    s.release(replacement);
    assert.equal(s.count,0);
    assert.equal(s.locked,false);
});
test("public locked notification can replace an episode and retain its one announcement",()=>{
    const s=fixture();let replacement=0;
    s.lockedChanged=locked=>{
        if(locked){s.lockedChanged=null;s.reset();replacement=s.acquire(true)}
    };
    assert.equal(s.acquire(true),0);
    assert.equal(s.count,1);
    assert.equal(s.locked,true);
    assert.equal(s.signals,1);
    assert.deepEqual(s.state.leases,[replacement]);
    s.release(replacement);
    assert.equal(s.count,0);
    assert.equal(s.locked,false);
});
test("every public release notification obeys locked implies positive count",()=>{
    const s=fixture();
    const check=()=>assert.ok(!s.locked||s.count>0);
    s.countChanged=check;s.lockedChanged=check;
    const a=s.acquire(true),b=s.acquire(true);
    s.release(a);s.release(b);
    assert.equal(s.count,0);
    assert.equal(s.locked,false);
});
