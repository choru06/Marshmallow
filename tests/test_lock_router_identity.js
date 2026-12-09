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
        suspendRequest:{running:false,start:args=>{requests.push(args);return true;}},
        suspendDeadline:{restart(){},stop(){}},helper:"bridge",lastRequest:[],notice:v=>notices.push(v)};
    scope.nativeLock={controller,lock(){controller.locked=true;return true;}};
    const names=["handles","pendingCurrent","clearPending","cancelIfRetired","secureObserved","request","startSuspend"];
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
