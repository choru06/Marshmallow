// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/PointerPull.qml"),"utf8");

// Run the production methods with synchronous property notifications and
// independent token ledgers for nested scroll owners; no Qt timing claim.
function fixture(source, viewsFirst=false) {
    const atomic = source.includes("readonly property bool holding: leaseState.owner");
    const values = {holding:false, lockedViews:[], leaseState:{owner:null,views:[]},
        leasePublication:{busy:false,pending:[]}, retiredContact:false, destroying:false, usable:true, follows:true, Qt:{NoFocus:0,MouseFocusReason:1}};
    const callbacks={holding:null,views:null,acquired:null,released:null};
    const ledgers=[];
    const published={holding:false,lockedViews:values.leaseState.views};
    const evaluating=new Set();
    function notify(key,value,callback){
        // Like the failing Qt binding, suppress a nested evaluation of
        // the same property until its synchronous observer returns.
        if(evaluating.has(key)||published[key]===value)return;
        published[key]=value;
        evaluating.add(key);
        try{if(callback)callback(value)}
        finally{evaluating.delete(key)}
    }
    const scope=new Proxy(values,{
        get(obj,key){
            if(atomic&&(key==="holding"||key==="lockedViews")) return published[key];
            return obj[key];
        },
        set(obj,key,value){
            const held=scope.holding, views=scope.lockedViews;
            obj[key]=value;
            if(atomic&&key==="leaseState"){
                const emitHolding=()=>notify("holding",obj.leaseState.owner!==null,callbacks.holding);
                const emitViews=()=>notify("lockedViews",obj.leaseState.views,callbacks.views);
                if(viewsFirst){emitViews();emitHolding()}else{emitHolding();emitViews()}
            }else if(!atomic){
                if(held!==scope.holding&&callbacks.holding) callbacks.holding(scope.holding);
                if(views!==scope.lockedViews&&callbacks.views) callbacks.views(scope.lockedViews);
            }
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
    const names=["hold","unhold"];if(source.includes("function publishLease("))names.push("publishLease");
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
