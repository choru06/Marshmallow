// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/RemoteState.qml"),"utf8");
function fixture(src=source){
    const s={loading:false,saving:false,available:true,keyringAvailable:false,brightnessAvailable:false,
        monitors:[],profiles:[{id:"old"}],probeError:"",probedOnce:false,errorMessage:"",statusText:"",
        helper:"/remote.py",active:false,probeGate:{launching:false,finishing:false},
        probeProcess:{running:false,superseded:false,starts:0,start(){this.starts++;this.running=true;return true}},
        manageProcess:{action:"delete"},profileSaved(){}};
    const names=["refresh","finishProbe","applyProbe","finishManagement"];
    const functions=names.map(n=>{const i=src.indexOf("    function "+n+"(");return src.slice(i,src.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    return s;
}
const value=(profiles)=>({available:true,keyringAvailable:true,brightnessAvailable:true,monitors:[],profiles});
function onWrite(s,key,fn){
    let v=s[key];Object.defineProperty(s,key,{get:()=>v,set:n=>{v=n;fn(n)}});
}
test("superseded probe never resurrects deleted profiles during loadingChanged",()=>{
    const s=fixture();assert.equal(s.refresh(),true);
    s.finishManagement({ok:true,value:value([])});
    s.probeProcess.running=false;
    let nested=null;onWrite(s,"loading",v=>{if(!v)nested=s.refresh()});
    s.finishProbe({ok:true,value:value([{id:"old"}])});
    assert.equal(nested,false);assert.deepEqual(s.profiles,[]);
    assert.equal(s.probeProcess.starts,1);assert.equal(s.loading,false);
    assert.equal(s.refresh(),true);assert.equal(s.probeProcess.starts,2);
});
test("normal and failed completion release loading only after complete publication",()=>{
    for(const ok of [true,false]){
        const s=fixture();s.refresh();s.probeProcess.running=false;
        let seen=null,nested=null;
        onWrite(s,"loading",v=>{if(!v){seen={profiles:s.profiles,error:s.probeError,once:s.probedOnce};nested=s.refresh();}});
        s.finishProbe(ok?{ok:true,value:value([{id:"new"}])}:{ok:false});
        assert.equal(nested,false);assert.equal(seen.once,true);
        assert.equal(seen.profiles[0].id,ok?"new":"old");
        assert.equal(!!seen.error,!ok);
        assert.equal(s.loading,false);
    }
});
test("mutation completion during launch publication preserves supersession evidence",()=>{
    const s=fixture();
    onWrite(s,"loading",v=>{if(v)s.finishManagement({ok:true,value:value([])})});
    assert.equal(s.refresh(),true);assert.equal(s.probeProcess.superseded,true);
    s.probeProcess.running=false;s.finishProbe({ok:true,value:value([{id:"old"}])});
    assert.deepEqual(s.profiles,[]);assert.equal(s.loading,false);
});
test("failed start releases reservation and reports retry",()=>{
    const s=fixture();s.probeProcess.start=()=>false;
    assert.equal(s.refresh(),false);assert.equal(s.loading,false);
    assert.ok(s.probeError);assert.equal(s.probeGate.launching,false);
    assert.equal(s.probeGate.finishing,false);
});
