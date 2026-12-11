// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/VolumeState.qml"),"utf8");
function fixture(kind){
    const C=kind[0].toUpperCase()+kind.slice(1), first={id:1},second={id:2}, nodes=kind==="source"?"sourceNodes":"outputNodes";
    const preference="preferredDefaultAudio"+C, busy=kind+"SelectionBusy",selector=kind==="source"?"selectSource":"selectOutputNode";
    const s={Pipewire:{ready:true,[preference]:null},outputSelectionAvailable:true,[kind]:first,[nodes]:[first,second],
        [busy]:false,["pending"+C]:null,[kind+"SelectionMessage"]:"",selectionGate:{source:null,sink:null},
        [kind+"SelectionDeadline"]:{running:false,restart(){this.running=true},stop(){this.running=false}}};
    const names=[kind+"SelectionLive","finish"+C+"Selection","observe"+C+"Selection",selector].filter(n=>source.includes("    function "+n+"("));
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"};}")(s));
    const observe=()=>s["observe"+C+"Selection"]();
    return {s,first,second,nodes,preference,busy,selector,observe};
}
test("input and output preference is not written after transient device removal",()=>{
    for(const kind of ["source","sink"]){
        const {s,first,second,nodes,preference,busy,selector,observe}=fixture(kind);
        let flag=false;
        Object.defineProperty(s,busy,{get:()=>flag,set:v=>{
            flag=v;if(v){s[nodes]=[first];observe();s[nodes]=[first,second];observe();}
        }});
        assert.equal(s[selector](second),false);
        assert.equal(s.Pipewire[preference],null);assert.equal(s[busy],false);
        assert.equal(s[kind+"SelectionDeadline"].running,false);
    }
});
test("normal requests stay busy until matching observed default",()=>{
    for(const kind of ["source","sink"]){
        const {s,second,preference,busy,selector,observe}=fixture(kind);
        assert.equal(s[selector](second),true);assert.equal(s.Pipewire[preference],second);
        assert.equal(s[busy],true);s[kind]=second;observe();
        assert.equal(s[busy],false);assert.equal(s[kind+"SelectionMessage"],"");
    }
});
test("observed default changes during publication do not need another preference write",()=>{
    for(const kind of ["source","sink"]){
        const {s,second,preference,busy,selector,observe}=fixture(kind);let flag=false;
        Object.defineProperty(s,busy,{get:()=>flag,set:v=>{flag=v;if(v){s[kind]=second;observe();}}});
        assert.equal(s[selector](second),true);assert.equal(s.Pipewire[preference],null);
        assert.equal(s[busy],false);assert.equal(s[kind+"SelectionMessage"],"");
    }
});

const screenSource=fs.readFileSync(path.join(__dirname,"../companion-shell/ScreenShell.qml"),"utf8").replace(/\r\n/g,"\n");
const queueSource=fs.readFileSync(path.join(__dirname,"../companion-shell/ActionQueue.js"),"utf8");
const AQ=new Function(queueSource.replace(/^\.pragma library\s*/,"")+"\nreturn {append,retiredNative,nextIndex};")();
function screenFixture(){
    const writes=[],cli=[];
    const provider=()=>({sink:{id:1},source:{id:2},sinkEpoch:0,sourceEpoch:0,sinkReady:true,sourceReady:true,micPercent:45,
        requestSound(verb,arg){writes.push([this,verb,arg]);return {level:50};}});
    const a=provider();
    const s={actionDispatchGate:{launching:false,finishing:false},audioState:a,standaloneMode:true,standaloneMonitor:false,actionQueue:[],actionMessage:"",
        sinkSelectionBusy:false,microphoneSelectionBusy:false,nativeRadioBusy:false,
        deviceVerbs:["volume","sound","mic-volume","brightness"],helper:"fixture",
        Qt:{callLater(){}},ActionQueue:AQ,
        action:{running:false,mutationToken:0,start(command){cli.push(command);return true;}},
        audioConfirm:{token:0,expected:null,gate:{launching:false,finishing:false,lease:null},restart(){},stop(){}},
        deviceState:{mutationBusy:false,canBeginScopedMutation(){return true;},beginScopedMutation(){return 1;},
            liveMutation(){return true;},beginMutation(){return 2;},finishMutation(){}}
    };
    s.scene=s;
    Object.defineProperty(s,"liveVolume",{get:()=>s.audioState?.sinkReady?s.audioState:null});
    const names=["nativeAudio","audioAuthority","audioAuthorityCurrent","startNativeAudio","finishNativeAudio","nativeRadio",
        "nativeMutationScope","deviceActionBlocked","runAction","startAction","nextAction"].filter(n=>screenSource.includes("    function "+n+"("));
    const funcs=names.map(n=>{const i=screenSource.indexOf("    function "+n+"(");return screenSource.slice(i,screenSource.indexOf("\n    }",i)+6);});
    Object.assign(s,new Function("s","with(s){"+funcs.join("\n")+";return {"+names.join(",")+"};}")(s));
    return {s,a,writes,cli,provider};
}
test("queued native sound cannot target a different lifetime or fall back to CLI",()=>{
    for(const retire of [
        (s,a)=>{a.sink={id:1};a.sinkEpoch++;},
        (s,a)=>{a.sinkEpoch+=2;},
        (s,a)=>{a.sinkReady=false;a.sinkEpoch++;},
        (s,a,provider)=>{s.audioState=provider();},
    ]){
        const {s,a,writes,cli,provider}=screenFixture();
        s.action.running=true;s.runAction("sound","mute");
        assert.equal(s.actionQueue.length,1);
        retire(s,a,provider);s.action.running=false;s.nextAction();
        assert.equal(writes.length,0);assert.equal(cli.length,0);assert.equal(s.actionQueue.length,0);
        a.sinkReady=true;s.audioState=a;
        assert.equal(s.runAction("sound","up"),true);assert.equal(writes.length,1);
    }
});
test("audio gesture is revalidated after synchronous slot publication",()=>{
    for(const verb of ["volume","sound","mic-volume"]){
        const {s,a,writes,cli}=screenFixture();
        s.deviceState.beginScopedMutation=()=>{if(verb==="mic-volume")a.sourceEpoch++;else a.sinkEpoch++;return 1;};
        assert.equal(s.runAction(verb,"50"),false);
        assert.equal(writes.length,0);assert.equal(cli.length,0);assert.equal(s.audioConfirm.token,0);
    }
});
test("unrelated microphone lifetime and consecutive gain coalescing preserve valid output intent",()=>{
    const {s,a,writes,cli}=screenFixture();
    s.action.running=true;s.runAction("volume","40");s.runAction("volume","60");s.runAction("sound","down");
    assert.equal(s.actionQueue.length,2);a.sourceEpoch++;
    s.action.running=false;s.nextAction();
    assert.equal(writes.length,1);assert.equal(writes[0][2],"60");assert.equal(cli.length,0);
    s.finishNativeAudio({ok:true});s.nextAction();
    assert.equal(writes.length,2);assert.equal(writes[1][2],"down");
});
test("replacement during dequeue notification cannot retarget a native write",()=>{
    const {s,a,writes,cli}=screenFixture();
    s.action.running=true;s.runAction("sound","down");s.action.running=false;
    let queue=s.actionQueue;
    Object.defineProperty(s,"actionQueue",{get:()=>queue,set:v=>{queue=v;a.sinkEpoch++;}});
    s.nextAction();
    assert.equal(writes.length,0);assert.equal(cli.length,0);
});

test("retired audio entries do not consume all eight slots needed by a fresh gesture",()=>{
    const {s,a,writes,cli}=screenFixture();
    s.action.running=true;
    for(let i=0;i<8;i++)s.runAction("sound","up");
    assert.equal(s.actionQueue.length,8);
    a.sinkEpoch++;
    s.runAction("sound","down");
    assert.equal(s.actionQueue.length,1);
    s.action.running=false;s.nextAction();
    assert.equal(writes.length,1);assert.equal(writes[0][2],"down");assert.equal(cli.length,0);
});
test("replacement provider cannot confirm an old receipt even when it shares the node and epoch",()=>{
    const {s,a,provider}=screenFixture();
    let observed=0,result;
    s.deviceState.finishMutation=(token,value)=>{result=value;};
    s.runAction("volume","50");
    const b=provider();b.sink=a.sink;b.sinkEpoch=a.sinkEpoch;
    b.soundObservation=()=>{observed++;return {matches:true,value:{sound:{value:50,muted:false}}};};
    s.audioState=b;
    const timer=screenSource.slice(screenSource.indexOf("    Timer {\n        id: audioConfirm"));
    const body=timer.slice(timer.indexOf("        onTriggered: {")+22,timer.indexOf("\n        }"));
    new Function("s","with(s){with(audioConfirm){"+body+"}}")(s);
    assert.equal(observed,0);assert.equal(result.ok,false);assert.equal(s.audioConfirm.token,0);
});

function leaseFixture(){
    const f=screenFixture(),old=f.s.deviceState,oldResults=[],newResults=[];
    old.finishMutation=(t,r)=>oldResults.push([t,r.ok]);
    const replacement={...old,finishMutation:(t,r)=>newResults.push([t,r.ok])};
    return {...f,old,replacement,oldResults,newResults};
}
test("audio provider replacement during lease acquisition never retargets its token",()=>{
    const {s,old,replacement,oldResults,newResults,writes}=leaseFixture();
    old.beginScopedMutation=()=>{s.deviceState=replacement;return 1;};
    assert.equal(s.runAction("volume","50"),false);
    assert.deepEqual(writes,[]);assert.deepEqual(oldResults,[[1,false]]);
    assert.deepEqual(newResults,[]);assert.equal(s.audioConfirm.token,0);
});
test("audio provider replacement during token publication prevents write",()=>{
    const {s,replacement,oldResults,newResults,writes}=leaseFixture();let token=0;
    Object.defineProperty(s.audioConfirm,"token",{get:()=>token,set:v=>{token=v;if(v)s.deviceState=replacement;}});
    assert.equal(s.runAction("volume","50"),false);
    assert.deepEqual(writes,[]);assert.deepEqual(oldResults,[[1,false]]);
    assert.deepEqual(newResults,[]);assert.equal(token,0);
});
test("audio provider replacement before observation cannot confirm against new owner",()=>{
    const {s,a,replacement,oldResults,newResults}=leaseFixture();
    assert.equal(s.runAction("volume","50"),true);
    let reads=0;a.soundObservation=()=>{reads++;return {matches:true,value:{}};};
    s.deviceState=replacement;
    const timer=screenSource.slice(screenSource.indexOf("    Timer {\n        id: audioConfirm"));
    const body=timer.slice(timer.indexOf("        onTriggered: {")+22,timer.indexOf("\n        }"));
    new Function("s","with(s){with(audioConfirm){"+body+"}}")(s);
    assert.equal(reads,0);assert.deepEqual(oldResults,[[1,false]]);
    assert.deepEqual(newResults,[]);assert.equal(s.audioConfirm.token,0);
});
test("audio provider retired during synchronous write cannot arm confirmation",()=>{
    const {s,a,replacement,oldResults,newResults}=leaseFixture();let armed=0;
    a.requestSound=()=>{s.deviceState=replacement;return {level:50};};
    s.audioConfirm.restart=()=>armed++;
    assert.equal(s.runAction("volume","50"),false);
    assert.deepEqual(oldResults,[[1,false]]);assert.deepEqual(newResults,[]);
    assert.equal(armed,0);assert.equal(s.audioConfirm.token,0);
});
test("audio admission reserves before reentrant provider replacement",()=>{
    const {s,old,replacement,oldResults,newResults,writes}=leaseFixture();let nested;
    old.beginScopedMutation=()=>{s.deviceState=replacement;nested=s.runAction("volume","70");return 1;};
    assert.equal(s.runAction("volume","50"),false);
    assert.equal(nested,false);assert.deepEqual(writes,[]);
    assert.deepEqual(oldResults,[[1,false]]);assert.deepEqual(newResults,[]);
});
test("audio completion retires only once and blocks synchronous replacement admission",()=>{
    const {s,replacement,oldResults,newResults,writes}=leaseFixture();
    assert.equal(s.runAction("volume","50"),true);
    let token=s.audioConfirm.token,nested;
    Object.defineProperty(s.audioConfirm,"token",{get:()=>token,set:v=>{
        token=v;if(!v){s.deviceState=replacement;nested=s.runAction("volume","70");}
    }});
    s.finishNativeAudio({ok:true});s.finishNativeAudio({ok:true});
    assert.equal(nested,false);assert.equal(writes.length,1);
    assert.deepEqual(oldResults,[[1,true]]);assert.deepEqual(newResults,[]);
    assert.equal(token,0);
});

test("queued native audio remains queued while the original issuer still owns confirmation",()=>{
    const {s,replacement,writes,oldResults,newResults}=leaseFixture();
    assert.equal(s.runAction("volume","50"),true);
    s.action.running=true;s.runAction("volume","70");s.action.running=false;
    s.deviceState=replacement;s.nextAction();
    assert.equal(s.actionQueue.length,1);assert.equal(writes.length,1);
    s.finishNativeAudio({ok:false});s.nextAction();
    assert.equal(s.actionQueue.length,0);assert.equal(writes.length,2);
    assert.equal(writes[1][2],"70");
    assert.deepEqual(oldResults,[[1,false]]);assert.deepEqual(newResults,[]);
});
test("fresh native audio intent queues while old issuer confirmation is pending",()=>{
    const {s,replacement,writes}=leaseFixture();
    assert.equal(s.runAction("volume","50"),true);
    s.deviceState=replacement;s.runAction("volume","70");
    assert.equal(s.actionQueue.length,1);assert.equal(writes.length,1);
    s.finishNativeAudio({ok:false});s.nextAction();
    assert.equal(s.actionQueue.length,0);assert.equal(writes.length,2);
    assert.equal(writes[1][2],"70");
});
test("local audio gate blocks only the audio lane across issuer replacement",()=>{
    const {s,replacement}=leaseFixture();
    assert.equal(s.runAction("volume","50"),true);
    s.deviceState=replacement;s.standaloneMonitor=true;
    s.taskMonitor={canRadio:verb=>verb==="brightness",radioBusyFor:()=>false};
    assert.equal(s.deviceActionBlocked("volume"),true);
    assert.equal(s.deviceActionBlocked("brightness"),false);
    s.finishNativeAudio({ok:false});
    assert.equal(s.deviceActionBlocked("volume"),false);
});
