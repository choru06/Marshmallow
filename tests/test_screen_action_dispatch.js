// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const read=name=>fs.readFileSync(path.join(__dirname,"../companion-shell",name),"utf8");
const source=read("ScreenShell.qml");
const copyLaunch=new Function(read("BridgeRequestLogic.js").replace(/^\.pragma library\s*/m,"")+"\nreturn copyLaunch;")();
function fixture(){
    const calls=[],finished=[],notices=[],scheduled=[];
    const s={actionDispatchGate:{launching:false,finishing:false},actionQueue:[],actionMessage:"",page:"controls",
        deviceVerbs:["volume","brightness","wifi-disconnect","wifi-join-open"],wifiDisconnecting:"",
        helper:"/fixture/bridge.py",audioAuthority:()=>null,nativeRadio:()=>false,standaloneMonitor:false,
        standaloneMode:false,microphoneSelectionBusy:false,sinkSelectionBusy:false,nativeRadioBusy:false,
        audioConfirm:{token:0},nativeAudio:()=>false,deviceActionBlocked:()=>false,
        deviceState:{stale:false,beginMutation(){return 7;},liveMutation(t){return t===7;},finishMutation(t,r){finished.push([t,r.ok]);}},
        action:{verb:"",mutationToken:0,running:false,start(command){
            if(!copyLaunch(command,{}))return false;
            calls.push(command);this.running=true;return true;
        }},Qt:{callLater(fn){scheduled.push(fn);}},nextAction(){},showNotice(t){notices.push(t);},
        refreshWindows(){},closeRefresh:{restart(){}},wifiOpenJoinFinished(ok,m){notices.push([ok,m]);}};
    s.scene=s;
    const names=["runAction","startAction","completeAction","releaseActionMutation"].filter(n=>source.includes("    function "+n+"("));
    const fns=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+fns+";return {"+names.join(",")+"}}")(s));
    return {s,calls,finished,notices,scheduled};
}
test("rejected bridge argv releases the shared device write and schedules recovery",()=>{
    const {s,calls,finished,scheduled}=fixture();
    const accepted=s.startAction("volume",42);
    assert.deepEqual(calls,[]);assert.deepEqual(finished,[[7,false]]);
    assert.equal(accepted,false);
    assert.equal(s.action.mutationToken,0);assert.ok(s.actionMessage);assert.ok(scheduled.length);
    assert.equal(s.startAction("volume","42"),true);assert.equal(calls.length,1);
});
test("rejected open Wi-Fi join reports a terminal failure without a stranded lease",()=>{
    const {s,finished,notices}=fixture();
    const accepted=s.startAction("wifi-join-open",{});
    assert.deepEqual(finished,[[7,false]]);
    assert.equal(accepted,false);
    assert.equal(s.action.mutationToken,0);assert.equal(notices.length,1);assert.equal(notices[0][0],false);
});
test("non-device rejection reports failure without inventing a device lease",()=>{
    const {s,finished,calls}=fixture();
    const accepted=s.startAction("close",{});
    assert.deepEqual(finished,[]);assert.deepEqual(calls,[]);assert.ok(s.actionMessage);
    assert.equal(accepted,false);
});
test("publishing the legacy action token cannot overwrite the reserved command",()=>{
    const {s,calls}=fixture();let token=0,nested,armed=true;
    Object.defineProperty(s.action,"mutationToken",{get:()=>token,set:v=>{
        token=v;if(v&&armed){armed=false;nested=s.startAction("brightness","60");}
    }});
    const accepted=s.startAction("volume","42");
    assert.deepEqual(calls.map(c=>c.slice(2)),[["volume","42"]]);assert.equal(s.action.verb,"volume");
    assert.equal(accepted,true);assert.equal(nested,false);
});
test("normal device command is not retired until the accepted bridge completion",()=>{
    const {s,calls,finished}=fixture();s.startAction("volume","42");
    assert.deepEqual(calls.map(c=>c.slice(2)),[["volume","42"]]);assert.equal(s.action.mutationToken,7);
    assert.deepEqual(finished,[]);
});

test("invalid argv is rejected without invoking caller coercion",()=>{
    const {s,calls,finished}=fixture();
    let coercions=0;
    const arg={toString(){coercions++;throw Error("must not coerce argv");}};
    const accepted=s.startAction("volume",arg);
    assert.equal(coercions,0);
    assert.deepEqual(calls,[]);assert.deepEqual(finished,[[7,false]]);
    assert.equal(s.action.mutationToken,0);assert.equal(accepted,false);
});

function observeOnce(obj,key,fn) {
    let value=obj[key],armed=true;
    Object.defineProperty(obj,key,{get:()=>value,set:next=>{
        value=next;if(armed){armed=false;fn(next);}
    }});
}
function replacementProvider() {
    const calls=[];
    return {calls,stale:false,beginMutation(){calls.push("begin");return 7;},liveMutation(t){return t===7;},
        finishMutation(t,r){calls.push(["finish",t,r.ok]);}};
}
test("revocation after bridge token publication prevents dispatch",()=>{
    const {s,calls,finished}=fixture();
    observeOnce(s.action,"mutationToken",()=>s.deviceState.liveMutation=()=>false);
    assert.equal(s.startAction("volume","42"),false);
    assert.deepEqual(calls,[]);assert.deepEqual(finished,[[7,false]]);
    assert.equal(s.action.mutationToken,0);
});
test("replacing the device provider during preparation cannot acquire a new lease",()=>{
    const {s,calls,finished}=fixture(),replacement=replacementProvider();
    observeOnce(s,"actionMessage",()=>s.deviceState=replacement);
    assert.equal(s.startAction("volume","42"),false);
    assert.deepEqual(calls,[]);assert.deepEqual(finished,[]);assert.deepEqual(replacement.calls,[]);
    assert.equal(s.action.mutationToken,0);
});
test("replacement during original lease registration releases only the original provider",()=>{
    const {s,calls,finished}=fixture(),replacement=replacementProvider(),original=s.deviceState;
    original.beginMutation=()=>{s.deviceState=replacement;return 7;};
    assert.equal(s.startAction("volume","42"),false);
    assert.deepEqual(calls,[]);assert.deepEqual(finished,[[7,false]]);
    assert.deepEqual(replacement.calls,[]);assert.equal(s.action.mutationToken,0);
});
test("accepted bridge completion cannot deliver its token to a replacement provider",()=>{
    const {s,calls,finished}=fixture(),replacement=replacementProvider();
    assert.equal(s.startAction("volume","42"),true);
    s.deviceState=replacement;s.action.running=false;s.completeAction({ok:true});
    assert.equal(calls.length,1);assert.deepEqual(finished,[[7,true]]);
    assert.deepEqual(replacement.calls,[]);assert.equal(s.action.mutationToken,0);
});
function wifiFixture(){
    const f=fixture(),id="12345678-1234-1234-1234-123456789abc@4";
    f.s.standaloneMode=true;f.s.device={wifiList:[{active:true,disconnectId:id}]};
    return {...f,id};
}
test("Wi-Fi progress publication cannot let another action steal the bridge slot",()=>{
    const {s,id,calls,finished}=wifiFixture();let nested;
    observeOnce(s,"wifiDisconnecting",()=>nested=s.runAction("volume","50"));
    assert.equal(s.runAction("wifi-disconnect",id),true);
    assert.equal(nested,false);assert.deepEqual(calls.map(c=>c.slice(2)),[["wifi-disconnect",id]]);
    s.action.running=false;s.completeAction({ok:true});
    assert.deepEqual(finished,[[7,true]]);assert.equal(s.wifiDisconnecting,"");
});
test("a retired active Wi-Fi connection cannot dispatch after progress publication",()=>{
    const {s,id,calls,finished}=wifiFixture();
    observeOnce(s,"wifiDisconnecting",()=>s.device={wifiList:[{active:true,disconnectId:id.slice(0,-1)+"5"}]});
    assert.equal(s.runAction("wifi-disconnect",id),false);
    assert.deepEqual(calls,[]);assert.deepEqual(finished,[[7,false]]);assert.equal(s.wifiDisconnecting,"");
});
test("Wi-Fi notice observers cannot dispatch a retired lease",()=>{
    const {s,id,calls,finished}=wifiFixture();
    const notice=s.showNotice;
    s.showNotice=text=>{notice(text);if(text==="Wi-Fi 연결을 해제하고 있습니다.")s.deviceState.liveMutation=()=>false;};
    assert.equal(s.runAction("wifi-disconnect",id),false);
    assert.deepEqual(calls,[]);assert.deepEqual(finished,[[7,false]]);assert.equal(s.wifiDisconnecting,"");
});
test("normal Wi-Fi disconnect keeps pending marker until completion",()=>{
    const {s,id,calls,finished}=wifiFixture();
    assert.equal(s.runAction("wifi-disconnect",id),true);
    assert.deepEqual(calls.map(c=>c.slice(2)),[["wifi-disconnect",id]]);
    assert.equal(s.wifiDisconnecting,id);assert.deepEqual(finished,[]);
    s.action.running=false;s.completeAction({ok:true});
    assert.equal(s.wifiDisconnecting,"");assert.deepEqual(finished,[[7,true]]);
});
