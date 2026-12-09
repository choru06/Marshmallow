// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/DisplayIdentifyState.qml"),"utf8");
const Logic=require("./qml_js_loader")("standalone/StandaloneLogic.js");
function fixture(){
    const a={name:"DP-1",x:0,y:0,width:1280,height:720},b={name:"DP-2",x:1280,y:0,width:1280,height:720};
    const s={screens:[a,b],allowed:true,request:null,dispatchGate:{busy:false,candidate:null},
        expiry:{running:false,restart(){this.running=true},stop(){this.running=false}}};
    const names=["sameScreens","requestCurrent","invalidate","begin","cancel","rowFor"].filter(n=>source.includes("    function "+n+"("));
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    Object.defineProperties(s,{rows:{get:()=>Logic.displayIdentificationRows(s.screens)},topologyKey:{get:()=>JSON.stringify(s.rows)},
        active:{get:()=>s.requestCurrent(s.request)},owner:{get:()=>s.request?s.request.name:""}});
    function replace(screens){
        s.screens=screens;s.invalidate();
    }
    return {a,b,s,replace};
}
test("identical geometry is not proof of a surviving output",()=>{
    const {a,b,s,replace}=fixture();assert.equal(s.begin(a.name,a),true);
    replace([b,a]);assert.equal(s.active,true);
    const next={...a};replace([next,b]);
    assert.equal(s.active,false);assert.equal(s.rowFor(a.name),null);
    assert.equal(s.begin(a.name,a),false);assert.equal(s.begin(next.name,next),true);
    assert.equal(s.cancel(a.name,a),false);assert.equal(s.active,true);
    assert.equal(s.cancel(next.name,next),true);assert.equal(s.expiry.running,false);
});
test("legacy explicit owner names still support restart and cancellation",()=>{
    const {a,b,s,replace}=fixture();assert.equal(s.begin(a.name),true);
    assert.equal(s.begin(b.name),true);assert.equal(s.cancel(a.name),false);
    replace([a]);assert.equal(s.active,false);assert.equal(s.expiry.running,false);
});

test("synchronous replacement and restoration during publication permanently retire identification",()=>{
    for(const boundary of ["request","timer"]){
        const {a,b,s,replace}=fixture();
        let nested=null;
        function revoke(){
            nested=s.begin(b.name,b);
            replace([{...a},b]);
            replace([a,b]);
        }
        if(boundary==="request"){
            let value=null;
            Object.defineProperty(s,"request",{get:()=>value,set:v=>{value=v;if(v)revoke();}});
        }else{
            s.expiry.restart=function(){this.running=true;revoke();};
        }
        assert.equal(s.begin(a.name,a),false);
        assert.equal(nested,false);
        assert.equal(s.active,false);
        assert.equal(s.request,null);
        assert.equal(s.expiry.running,false);
        assert.equal(s.rowFor(a.name),null);
    }
});
test("cancellation cannot clear a new reentrant identification",()=>{
    const {a,b,s}=fixture();
    assert.equal(s.begin(a.name,a),true);
    let nested=null,value=s.request;
    Object.defineProperty(s,"request",{get:()=>value,set:v=>{value=v;if(!v)nested=s.begin(b.name,b);}});
    assert.equal(s.cancel(a.name,a),true);
    assert.equal(nested,false);
    assert.equal(s.request,null);
    assert.equal(s.expiry.running,false);
    assert.equal(s.begin(b.name,b),true);
    assert.equal(s.owner,b.name);
});
