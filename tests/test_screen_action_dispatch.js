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
        deviceState:{beginMutation(){return 7;},finishMutation(t,r){finished.push([t,r.ok]);}},
        action:{verb:"",mutationToken:0,running:false,start(command){
            if(!copyLaunch(command,{}))return false;
            calls.push(command);this.running=true;return true;
        }},Qt:{callLater(fn){scheduled.push(fn);}},nextAction(){},showNotice(t){notices.push(t);},
        refreshWindows(){},closeRefresh:{restart(){}},wifiOpenJoinFinished(ok,m){notices.push([ok,m]);}};
    s.scene=s;
    const names=["startAction","completeAction"].filter(n=>source.includes("    function "+n+"("));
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
