// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/LockRouter.qml"),"utf8");
function fixture(){
    const requests=[],notices=[];
    const controller={locked:false,secure:false};
    const modern=source.includes("property var pendingIntent:");
    const scope={nativeEffective:true,controller,pending:"",pendingLock:null,pendingController:null,pendingIntent:null,
        requestGate:{generation:0,requesting:false,dispatching:false,retiring:false},
        theme:{lockProvider:"native",paper:{},berry:{}},Qt:{rgba:()=>"color"},
        suspendRequest:{running:false,start:args=>{requests.push(args);return true;}},
        swaylockRequest:{start:args=>{requests.push(args);return true;}},
        suspendDeadline:{restart(){},stop(){}},helper:"bridge",lastRequest:[],notice:v=>notices.push(v)};
    scope.nativeLock={controller,available:true,lock(){controller.locked=true;return true;}};
    if(modern){
        Object.defineProperty(scope,"pending",{get:()=>scope.pendingIntent?.kind||""});
        Object.defineProperty(scope,"pendingLock",{get:()=>scope.pendingIntent?.lock||null});
        Object.defineProperty(scope,"pendingController",{get:()=>scope.pendingIntent?.controller||null});
    }
    const names=["handles","intentCurrent","pendingCurrent","providerChanged","clearPending","cancelIfRetired","secureObserved","request","fallback","startSuspend"];
    const functions=names.filter(name=>source.includes("    function "+name+"(")).map(name=>{
        const at=source.indexOf("    function "+name+"("),end=source.indexOf("\n    }",at);
        return source.slice(at,end+6);
    });
    const handler=source.match(/function onSecureChanged\(\) \{([\s\S]*?)\n        \}/);
    const api=new Function("s","with(s){"+functions.join("\n")+";return {"+names.filter(n=>source.includes("    function "+n+"(")).join(",")+"};}")(scope);
    function observe(){
        if(api.secureObserved) api.secureObserved();
        else if(scope.controller.secure){
            if(scope.pending==="suspend")api.startSuspend();
            else scope.pending="";
        }
    }
    return {scope,api,requests,notices,observe,retire(){if(api.providerChanged)api.providerChanged();else if(api.cancelIfRetired)api.cancelIfRetired();}};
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

function observePending(s,callback){
    const key=source.includes("property var pendingIntent:")?"pendingIntent":"pending";
    let value=s[key];
    Object.defineProperty(s,key,{get:()=>value,set:next=>{
        value=next;callback(s.pending);
    }});
}
test("provider replacement during pending publication never calls the replacement lock",()=>{
    const f=fixture(),s=f.scope;
    let calls=0;
    observePending(s,pending=>{
        if(pending==="suspend"){
            s.nativeLock={controller:s.controller,available:true,lock(){calls++;return true;}};
            f.retire();
        }
    });
    assert.equal(f.api.request("suspend"),true);
    assert.equal(calls,0);
    assert.equal(s.pending,"");
    assert.equal(f.requests.length,0);
});
test("pending retirement cannot dispatch suspend through a replacement or ABA provider",()=>{
    for(const mode of ["replacement","aba","unlocked"]){
        const f=fixture(),s=f.scope;
        assert.equal(f.api.request("suspend"),true);
        observePending(s,pending=>{
            if(pending!=="")return;
            if(mode==="unlocked"){s.controller.locked=false;return;}
            const prior=s.nativeLock;
            s.nativeLock={...prior};f.retire();
            if(mode==="aba"){s.nativeLock=prior;f.retire();}
        });
        s.controller.secure=true;
        f.observe();
        assert.equal(f.requests.length,0,mode);
        assert.equal(s.pending,"");
    }
});
test("reentrant request during retirement cannot reuse the clearing slot",()=>{
    const f=fixture(),s=f.scope;
    assert.equal(f.api.request("suspend"),true);
    let nested;
    observePending(s,pending=>{
        if(pending==="")nested=f.api.request("lock");
    });
    s.controller.secure=true;
    f.observe();
    assert.equal(nested,false);
    assert.equal(f.requests.length,1);
    assert.equal(s.pending,"");
});
test("provider changes while fallback notice is emitted retire the original request",()=>{
    const f=fixture(),s=f.scope;
    s.nativeLock.lock=()=>false;
    s.notice=()=>{s.nativeLock={...s.nativeLock};f.retire();};
    assert.equal(f.api.request("suspend"),true);
    assert.equal(f.requests.length,0);
    assert.equal(s.pending,"");
});
test("synchronous secure observation consumes the exact pending suspend only once",()=>{
    const f=fixture(),s=f.scope;
    s.nativeLock.lock=()=>{s.controller.locked=true;s.controller.secure=true;f.observe();return true;};
    assert.equal(f.api.request("suspend"),true);
    assert.equal(s.pending,"");
    assert.equal(f.requests.length,1);
    f.observe();assert.equal(f.requests.length,1);
});
