// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/AppLabState.qml"),"utf8");
function fixture(){
    const s={requestGate:{launching:false,selecting:false,completing:false},inFlight:null,nextToken:0,selectedId:"a",apps:[{id:"a"},{id:"b"}],
        detail:{id:"a"},previews:[],previewSignature:"",iconStyle:"",iconOverride:false,savedProfile:null,profileDraft:{engine:"qt"},
        drafts:{},message:"",isError:false,lastOperation:"",profileSupported:true,profileEngines:[["qt"]],
        defaultProfile:()=>({engine:"qt"}),normalizedProfile:p=>({...p}),validDetailResult:r=>r.app.id===s.selectedId,
        rememberDraft(){},updateCommitted(r){s.detail=r.app;s.savedProfile=r.profile;},
        configurationChanged(){},Qt:{callLater(){}},transport:{calls:[],run(token,payload){this.calls.push([token,payload]);return true;}}};
    Object.defineProperty(s,"busy",{get:()=>s.inFlight!==null});s.state=s;
    const names=["fail","requestBlocked","request","dispatchRequest","selectApp","complete","publishResult"].filter(n=>source.includes("    function "+n+"("));
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    return s;
}
function onWrite(s,key,f){let v=s[key],once=false;Object.defineProperty(s,key,{get:()=>v,set:n=>{v=n;if(!once){once=true;f(n);}}});}
test("request registration cannot be replaced from lastOperationChanged",()=>{
    const s=fixture();let nested;
    onWrite(s,"lastOperation",()=>{nested=s.selectApp("b");});
    assert.equal(s.request("save-profile",{appId:"a"}),true);
    assert.equal(nested,false);assert.equal(s.selectedId,"a");
    assert.equal(s.transport.calls.length,1);assert.equal(s.inFlight.appId,"a");
});
test("selection publication cannot interleave another selection",()=>{
    const s=fixture();let nested;
    onWrite(s,"selectedId",()=>{nested=s.selectApp("a");});
    assert.equal(s.selectApp("b"),true);
    assert.equal(nested,false);assert.equal(s.selectedId,"b");
    assert.equal(s.transport.calls.length,1);assert.equal(s.inFlight.appId,"b");
});
test("completion retains ownership through profile commit and message",()=>{
    const s=fixture();assert.equal(s.request("save-profile",{appId:"a",profile:{engine:"qt"}}),true);
    const token=s.inFlight.token;let nested,duplicate;
    onWrite(s,"inFlight",()=>{nested=s.selectApp("b");});
    onWrite(s,"detail",()=>{duplicate=s.complete(token,{ok:false,message:"duplicate"});});
    s.complete(token,{ok:true,app:{id:"a"},profile:{engine:"qt"},message:"saved"});
    assert.equal(nested,false);assert.equal(s.selectedId,"a");assert.equal(s.message,"saved");
    assert.equal(s.inFlight,null);assert.equal(s.transport.calls.length,1);
    assert.equal(s.selectApp("b"),true);assert.equal(s.inFlight.appId,"b");
});
test("transport replacement during registration cannot redirect the command",()=>{
    const s=fixture(),old=s.transport;const replacement={calls:[],run(...a){this.calls.push(a);return true;}};
    onWrite(s,"inFlight",()=>{s.transport=replacement;});
    assert.equal(s.request("reset-icon",{appId:"a"}),false);
    assert.equal(old.calls.length,0);assert.equal(replacement.calls.length,0);assert.equal(s.inFlight,null);
});
test("ordinary synchronous result and rejected start leave the slot reusable",()=>{
    const s=fixture();s.transport.run=(token,payload)=>{s.complete(token,{ok:true,app:{id:"a"},profile:{engine:"qt"},message:"done"});return true;};
    assert.equal(s.request("detail",{appId:"a"}),true);assert.equal(s.inFlight,null);assert.equal(s.message,"done");
    s.transport.run=()=>false;assert.equal(s.request("detail",{appId:"a"}),false);assert.equal(s.inFlight,null);
});
