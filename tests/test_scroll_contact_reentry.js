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
    let state = Logic.fresh(), count = 0, locked = false;
    const scope = { Logic, presentationActive: true, dragging: false, signals: 0,
        changed: null, countChanged: null, lockedChanged: null, delay: { running:false, restart(){this.running=true}, stop(){this.running=false} },
        lockStarted(){scope.signals++} };
    Object.defineProperties(scope, {
        state: {get(){return state}, set(next){
            const prior=state; state=next;
            if (scope.changed) scope.changed(prior,next);
        }},
        count: {get(){return count}, set(next){
            const prior=count; count=next;
            if (prior!==next && scope.countChanged) scope.countChanged(next);
        }},
        locked: {get(){return locked}, set(next){
            const prior=locked; locked=next;
            if (prior!==next && scope.lockedChanged) scope.lockedChanged(next);
        }}
    });
    const names=["acquire","beginHold","release","reset","publishState"];
    const functions=names.map(name=>{
        const found=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(found,name); return found[0];
    }).join("\n");
    Object.assign(scope,new Function("scope","with(scope){"+functions+"\nreturn {"+names.join(",")+"};}")(scope));
    return scope;
}

test("a retired immediate acquisition cannot lock a replacement delayed contact",()=>{
    const s=fixture(); let replacement=0;
    s.changed=(prior,next)=>{
        if (!prior.leases.length && next.leases.length) {
            s.changed=null;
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
    s.changed=(prior,next)=>{
        if (!prior.locked && next.locked) {
            s.changed=null;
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
    s.changed=(prior,next)=>{
        if (!prior.locked && next.locked) {
            s.changed=null;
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
        s.changed=(prior,next)=>{
            if (!prior.leases.length && next.leases.length) {
                s.changed=null; s.presentationActive=false; s.reset();
            }
        };
        assert.equal(s.acquire(immediate),0);
        assert.equal(s.state.leases.length,0);
        assert.equal(s.state.locked,false);
        assert.equal(s.delay.running,false);
        assert.equal(s.signals,0);
    }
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
