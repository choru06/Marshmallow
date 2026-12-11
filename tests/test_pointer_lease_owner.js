// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/PointerPull.qml"),"utf8");

// Run the production methods with synchronous property notifications and
// independent token ledgers for nested scroll owners; no Qt timing claim.
function fixture(source, viewsFirst=false) {
    const atomic = source.includes("property var leaseState:");
    const alias = source.match(/readonly property alias holding:\s*pull\.(\w+)/);
    const viewsAlias = source.match(/readonly property alias lockedViews:\s*pull\.(\w+)/);
    const change = source.match(/^    onLeaseStateChanged: (.+)$/m);
    const publish = change ? Function("scope", "with(scope){"+change[1]+"}") : null;
    const values = {holding:false, leaseHeld:false, leaseViews:[], lockedViews:[], leaseState:{owner:null,views:[]},
        retiredContact:false, destroying:false, usable:true, follows:true, Qt:{NoFocus:0,MouseFocusReason:1}};
    const callbacks={holding:null,views:null,acquired:null,released:null};
    const ledgers=[];
    const scope=new Proxy(values,{
        get(obj,key){
            if(viewsAlias&&key==="lockedViews") return obj[viewsAlias[1]];
            if(alias&&key==="holding") return obj[alias[1]];
            if(atomic&&key==="holding") return obj.leaseState.owner!==null;
            if(atomic&&key==="lockedViews") return obj.leaseState.views;
            return obj[key];
        },
        set(obj,key,value){
            const held=scope.holding, views=scope.lockedViews;
            obj[key]=value;
            if(key==="leaseState"&&publish) publish(scope);
            if(!(key==="leaseState"&&publish)&&held!==scope.holding&&callbacks.holding) callbacks.holding(scope.holding);
            if(views!==scope.lockedViews&&callbacks.views) callbacks.views(scope.lockedViews);
            return true;
        }
    });
    function ancestor(parent){
        const active=new Set();let serial=0;
        const node={parent,active,acquireScrollLock(){
            const token=++serial;active.add(token);
            if(callbacks.acquired)callbacks.acquired(node,token);
            return token;
        },releaseScrollLock(token){
            active.delete(token);
            if(callbacks.released)callbacks.released(node,token);
        }};
        ledgers.push(node);return node;
    }
    const outer=ancestor(null),inner=ancestor(outer);
    values.control={parent:inner,focusPolicy:1,activeFocus:false,
        forceActiveFocus(){this.activeFocus=true}};
    const names=["hold","unhold","publishLeaseState"].filter(name=>source.includes("function "+name+"("));
    const code=names.map(name=>{
        const match=source.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"));
        assert.ok(match,name);return match[0];
    }).join("\n");
    Object.assign(values,Function("scope","with(scope){"+code+"\nreturn {"+names.join(",")+"};}")(scope));
    return {scope,callbacks,outer,inner,ledgers};
}
function check(f,expected){
    assert.equal(f.scope.holding,expected>0);
    assert.equal(f.scope.lockedViews.length,expected*2);
    for(const node of f.ledgers)assert.equal(node.active.size,expected);
    for(const lease of f.scope.lockedViews)assert.ok(lease.view.active.has(lease.token));
}
test("holding=false observer can replace the hold without losing its leases",()=>{
    const f=fixture(source);f.scope.hold();
    check(f,1);
    f.callbacks.holding=held=>{if(!held){f.callbacks.holding=null;f.scope.hold()}};
    f.scope.unhold();
    check(f,1);
    f.scope.unhold();check(f,0);
});
test("an acquisition replaced inside the inner ancestor releases only its stale token",()=>{
    const f=fixture(source);
    f.callbacks.acquired=node=>{if(node===f.inner){
        f.callbacks.acquired=null;f.scope.unhold();f.scope.hold();
    }};
    f.scope.hold();check(f,1);
    f.scope.unhold();check(f,0);
});
test("an acquisition replaced during holding publication does not duplicate the ancestor walk",()=>{
    const f=fixture(source);
    f.callbacks.holding=held=>{if(held){
        f.callbacks.holding=null;f.scope.unhold();f.scope.hold();
    }};
    f.scope.hold();check(f,1);
    f.scope.unhold();check(f,0);
});
test("retirement during lease publication cannot continue acquiring outer owners",()=>{
    const f=fixture(source);
    f.callbacks.views=views=>{if(views.length===1){
        f.callbacks.views=null;f.scope.retiredContact=true;f.scope.unhold();
    }};
    f.scope.hold();check(f,0);
    f.scope.hold();check(f,0);
    f.scope.retiredContact=false;f.scope.hold();check(f,1);
    f.scope.unhold();check(f,0);
});
test("release callback can acquire new leases without old token release consuming them",()=>{
    const f=fixture(source);f.scope.hold();
    f.callbacks.released=()=>{f.callbacks.released=null;f.scope.hold()};
    f.scope.unhold();check(f,1);
    f.scope.unhold();check(f,0);
});
test("destruction cannot acquire another lease from a notification",()=>{
    const f=fixture(source);f.scope.hold();
    f.scope.destroying=true;
    f.callbacks.holding=held=>{if(!held){f.callbacks.holding=null;f.scope.hold()}};
    f.scope.unhold();check(f,0);
});

test("publication retirement and replacement are consistent in either binding notification order",()=>{
    for(const viewsFirst of [false,true]){
        const f=fixture(source,viewsFirst),observed=[];
        f.scope.hold();check(f,1);
        f.callbacks.holding=held=>{
            observed.push(held);
            if(!held&&observed.length===1)f.scope.hold();
        };
        f.scope.unhold();check(f,1);
        assert.deepEqual(observed,[false,true]);
        f.callbacks.holding=null;
        f.scope.unhold();check(f,0);
        f.callbacks.views=views=>{if(views.length===1){
            f.callbacks.views=null;f.scope.unhold();f.scope.hold();
        }};
        f.scope.hold();check(f,1);
        f.scope.unhold();check(f,0);
    }
});

test("public holding and lease-list notifications expose direct storage aliases",()=>{
 assert.match(source,/readonly property alias holding: pull\.leaseHeld/);
 assert.match(source,/readonly property alias lockedViews: pull\.leaseViews/);
 assert.ok(!source.includes("readonly property bool holding: leaseState.owner"));
});
