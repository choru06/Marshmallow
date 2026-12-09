// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/LockRouter.qml"),"utf8");
function fixture(){
    const requests=[],notices=[];
    const controller={locked:false,secure:false};
    const scope={nativeEffective:true,controller,pending:"",pendingLock:null,pendingController:null,
        pendingIntent:null,dispatchGate:{intent:null,busy:false},theme:{paper:{r:1,g:1,b:1},berry:{r:0,g:0,b:0}},
        Qt:{rgba(){return {toString(){return "#000000";}};}},
        swaylockRequest:{start:args=>{requests.push(args);return true;}},
        suspendRequest:{running:false,start:args=>{requests.push(args);return true;}},
        suspendDeadline:{restart(){},stop(){}},helper:"bridge",lastRequest:[],notice:v=>notices.push(v)};
    scope.nativeLock={controller,available:true,lock(){controller.locked=true;return true;}};
    if(source.includes("property var pendingIntent:")) {
        Object.defineProperties(scope,{
            pending:{configurable:true,get:()=>scope.pendingIntent?.kind||""},
            pendingLock:{get:()=>scope.pendingIntent?.lock||null},
            pendingController:{get:()=>scope.pendingIntent?.controller||null}
        });
    }
    const names=["handles","currentIntent","pendingCurrent","clearPending","retiredNotice","cancelIfRetired","secureObserved","request","settleIntent","fallback","startSuspend","dispatchIntent","timeoutPending"];
    const functions=names.filter(name=>source.includes("    function "+name+"(")).map(name=>{
        const at=source.indexOf("    function "+name+"("),end=source.indexOf("\n    }",at);
        return source.slice(at,end+6);
    });
    const handler=source.match(/function onSecureChanged\(\) \{([\s\S]*?)\n        \}/);
    const api=new Function("s","with(s){"+functions.join("\n")+";return {"+names.filter(n=>source.includes("    function "+n+"(")).join(",")+"};}")(scope);
    Object.assign(scope,api);
    function observe(){
        if(api.secureObserved) api.secureObserved();
        else if(scope.controller.secure){
            if(scope.pending==="suspend")api.startSuspend();
            else scope.pending="";
        }
    }
    return {scope,api,requests,notices,observe,retire(){if(api.cancelIfRetired)api.cancelIfRetired();}};
}
test("replacement provider and controller cannot inherit pending suspend",()=>{
    for(const kind of ["provider","controller","disabled"]){
        const {scope:s,api,requests,observe,retire}=fixture();
        assert.equal(api.request("suspend"),true);
        if(kind==="provider")s.nativeLock={...s.nativeLock};
        if(kind==="controller")s.controller={locked:true,secure:false};
        if(kind==="disabled")s.nativeEffective=false;
        retire();
        s.nativeEffective=true;
        s.controller.secure=true;
        observe();
        assert.equal(requests.length,0,kind);
        assert.equal(s.pending,"");
    }
});
test("same provider and controller dispatch only after locked and secure",()=>{
    const {scope:s,api,requests,observe}=fixture();
    assert.equal(api.request("suspend"),true);
    observe();
    assert.equal(requests.length,0);
    s.controller.secure=true;
    observe();
    assert.equal(requests.length,1);
    assert.equal(s.pending,"");
    observe();
    assert.equal(requests.length,1);
});

function onSet(obj,key,fn){let value=obj[key];Object.defineProperty(obj,key,{configurable:true,get:()=>value,set(v){value=v;fn(v);}});}
test("provider replacement during publication never dispatches to the new provider",()=>{
    const f=fixture(),s=f.scope,old=s.nativeLock;
    let oldCalls=0,newCalls=0;old.lock=()=>{oldCalls++;return true;};
    const replacement={controller:s.controller,available:true,lock(){newCalls++;return true;}};
    onSet(s,source.includes("property var pendingIntent:")?"pendingIntent":"pendingLock",v=>{
        if(v){s.nativeLock=replacement;f.retire();}
    });
    assert.equal(f.api.request("suspend"),true);
    assert.equal(oldCalls+newCalls,0);
    assert.equal(s.pending,"");
    assert.equal(f.requests.length,0);
});
test("already secure suspend cannot inherit a provider changed while clearing pending",()=>{
    const f=fixture(),s=f.scope;
    s.controller.locked=true;s.controller.secure=true;
    onSet(s,source.includes("property var pendingIntent:")?"pendingIntent":"pending",v=>{
        if(v===null||v===""){s.nativeLock={...s.nativeLock};f.retire();}
    });
    assert.equal(f.api.request("suspend"),true);
    assert.equal(f.requests.length,0);
});
test("secure signal emitted synchronously by lock dispatches once",()=>{
    const f=fixture(),s=f.scope;
    s.nativeLock.lock=()=>{s.controller.locked=true;s.controller.secure=true;f.observe();return true;};
    assert.equal(f.api.request("suspend"),true);
    assert.equal(f.requests.length,1);
    assert.equal(s.pending,"");
    f.observe();
    assert.equal(f.requests.length,1);
});
test("fallback notice cannot redirect old consent after provider retirement",()=>{
    const f=fixture(),s=f.scope;
    s.nativeLock.lock=()=>false;
    s.notice=()=>{s.nativeLock={...s.nativeLock};f.retire();};
    assert.equal(f.api.request("suspend"),true);
    assert.equal(f.requests.length,0);
    assert.equal(s.pending,"");
});
test("same-direction reentry during retirement cannot start a new request",()=>{
    const f=fixture(),s=f.scope;
    assert.equal(f.api.request("suspend"),true);
    let nested;
    onSet(s,source.includes("property var pendingIntent:")?"pendingIntent":"pending",v=>{
        if(v===null||v==="")nested=f.api.request("suspend");
    });
    s.controller.secure=true;f.observe();
    assert.equal(nested,false);
    assert.equal(f.requests.length,1);
    assert.equal(s.pending,"");
});
