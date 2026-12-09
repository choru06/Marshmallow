// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/DeviceState.qml"),"utf8");
function fixture(){
    const s={revision:0,serial:0,mutationToken:0,mutationOwner:null,mutationRevision:0,
        scopedMutations:{},scopedFields:{audio:["sound"],network:["wifi"]},activeRead:0,queuedRead:0,
        mutationGate:{busy:false,registering:null,finishing:0,draining:false,deferred:[]},
        readGate:{launching:false},reader:{full:true,running:false},viewers:[],value:{},stale:false,message:"",
        Qt:{callLater(){}},object:v=>v!==null&&typeof v==="object",validSnapshot:()=>false,validPartial:v=>!!v,
        plainSnapshot:v=>v,accept(v){s.value={...s.value,...v};},pump(){}};
    Object.defineProperty(s,"mutationBusy",{get:()=>s.mutationToken!==0||Object.keys(s.scopedMutations).length>0});
    const names=["queueRead","watch","forget","failed","liveMutation","canBeginScopedMutation","beginScopedMutation",
        "beginMutation","registerMutation","finishScopedMutation","drainMutationCompletions","finishMutation","completeMutation"]
        .filter(n=>source.includes("    function "+n+"("));
    const fns=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);});
    Object.assign(s,new Function("s","with(s){"+fns.join("\n")+";return {"+names.join(",")+"}}")(s));
    return s;
}
function during(s,key,callback){
    let value=s[key],done=false;
    Object.defineProperty(s,key,{get:()=>value,set(v){value=v;if(!done){done=true;callback(v);}}});
}
test("same-scope and exclusive requests cannot acquire a slot during registration",()=>{
    for(const outer of ["exclusive","scoped"]){
        const s=fixture();let nested;
        during(s,"revision",()=>{nested=outer==="exclusive"?s.beginScopedMutation("B","audio"):s.beginScopedMutation("B","audio");});
        const token=outer==="exclusive"?s.beginMutation("A"):s.beginScopedMutation("A","audio");
        assert.ok(token>0);assert.equal(nested,0);
        if(outer==="exclusive")assert.equal(s.mutationToken,token);
        else assert.equal(s.scopedMutations.audio.token,token);
    }
});
test("forget during registration returns no token for the destroyed owner",()=>{
    for(const scope of ["","audio"]){
        const s=fixture();const owner={};
        during(s,"revision",()=>s.forget(owner));
        const token=scope?s.beginScopedMutation(owner,scope):s.beginMutation(owner);
        assert.equal(token,0);assert.equal(s.mutationBusy,false);assert.equal(s.queuedRead,2);
        assert.ok(s.beginMutation({})>0);
    }
});
test("completion during slot publication cannot publish data before caller owns the token",()=>{
    const s=fixture();during(s,"mutationToken",token=>s.finishMutation(token,{ok:true,value:{sound:90}}));
    assert.equal(s.beginMutation({}),0);assert.equal(s.mutationBusy,false);
    assert.deepEqual(s.value,{});assert.equal(s.queuedRead,2);
});
test("a completion cannot recursively retire its slot or admit a replacement",()=>{
    const s=fixture(),token=s.beginMutation({});let nested;
    during(s,"mutationOwner",()=>{s.finishMutation(token,{ok:true,value:{sound:99}});nested=s.beginMutation({});});
    s.finishMutation(token,{ok:true,value:{sound:20}});
    assert.equal(nested,0);assert.equal(s.mutationBusy,false);assert.deepEqual(s.value,{sound:20});
});
test("another service completion during retirement is drained without losing its result",()=>{
    const s=fixture(),audio=s.beginScopedMutation("A","audio"),network=s.beginScopedMutation("B","network");
    assert.ok(audio>0&&network>audio);
    during(s,"value",()=>s.finishMutation(network,{ok:true,value:{wifi:"new"}}));
    s.finishMutation(audio,{ok:true,value:{sound:20}});
    assert.deepEqual(s.value,{sound:20,wifi:"new"});assert.equal(s.mutationBusy,false);
});

test("public scope availability does not cache a transient non-notifying gate",()=>{
    const s=fixture();let available;
    during(s,"scopedMutations",()=>{available=s.canBeginScopedMutation("network");});
    assert.ok(s.beginScopedMutation("A","audio")>0);
    assert.equal(available,true);
    assert.equal(s.canBeginScopedMutation("audio"),false);
});
test("forget tolerates another same-owner slot completing during retirement",()=>{
    const s=fixture(),owner={};
    const audio=s.beginScopedMutation(owner,"audio"),network=s.beginScopedMutation(owner,"network");
    assert.ok(audio>0&&network>0);
    during(s,"message",()=>s.finishMutation(network,{ok:true,value:{wifi:"new"}}));
    s.forget(owner);
    assert.equal(s.mutationBusy,false);
    assert.deepEqual(s.value,{wifi:"new"});
});
