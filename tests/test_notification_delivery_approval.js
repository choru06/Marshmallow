// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const {load,records}=require("./notification_delivery_fixture");
const read=name=>fs.readFileSync(path.join(__dirname,"../companion-shell",name),"utf8");
const policy=load(read("NotificationPolicy.js")),qml=read("Notifications.qml");
const {notes,order,targets}=records(policy,100);
const [one,two]=targets;
test("bulk consent is a bijection, not a duplicate-key membership test",()=>{
    assert.equal(policy.sameClearTargets([one,one],[one,two]),false);
    assert.equal(policy.sameClearTargets([one,two],[one,one]),false);
    assert.equal(policy.sameClearTargets([one,one],[one,one]),false);
    assert.equal(policy.sameClearTargets([null],[null]),false);
    assert.equal(policy.sameClearTargets([one,two],[two,one]),true);
    assert.equal(policy.sameClearTargets([],[]),true);
});
test("ambiguous deliveries never change their acknowledgement; unique peers remain eligible",()=>{
    const read={...order},empty={};
    for(const duplicate of [[notes[0],{...notes[0]},notes[1]],
        [{...notes[0]},notes[0],notes[1]],[notes[0],notes[0],notes[0],notes[1]]]){
        assert.equal(policy.markRead(duplicate,order,empty,[one]),empty);
        assert.equal(policy.markUnread(duplicate,order,read,[one]),read);
        const next=policy.markRead(duplicate,order,empty,[one,two]);
        assert.equal(next[1],undefined);assert.equal(next[2],2);
        const reopened=policy.markUnread(duplicate,order,read,[one,two]);
        assert.equal(reopened[1],1);assert.equal(reopened[2],undefined);
    }
    assert.equal(policy.markRead(notes,order,null,[one]),null);
    assert.equal(policy.markRead(notes,order,empty,[null]),empty);
    assert.equal(policy.markUnread(notes,order,read,[null]),read);
    assert.deepEqual(policy.markRead(notes,order,empty,[one]),Object.assign(Object.create(null),{1:1}));
    assert.equal(policy.markUnread(notes,order,read,[one])[1],undefined);
});
test("focus transfer cannot dispatch stale bulk acknowledgement to a changed scope or provider",()=>{
    const start=qml.indexOf("function markSelectionRead(targets) {");
    const end=qml.indexOf("    function clearSelection",start);
    assert.ok(start>=0 && end>start);
    const invoke=new Function("scope","targets","with(scope){"+qml.slice(start,end)+"\nmarkSelectionRead(targets);}");
    function run(change){
        let calls=0;
        const scope={center:{markRead(){calls++}},Policy:policy,readAvailable:true,
            unreadTargets:[one],markReadButton:{activeFocus:true},searchOpen:true,
            unreadOnly:false,Qt:{TabFocusReason:1},searchField:{forceActiveFocus(){change(scope)}}};
        invoke(scope,[one]);return calls;
    }
    assert.equal(run(()=>{}),1);
    assert.equal(run(s=>s.unreadTargets=[two]),0);
    assert.equal(run(s=>s.center={markRead(){throw Error("new provider used")}}),0);
    assert.equal(run(s=>s.readAvailable=false),0);
});
test("bulk mark unread has linear identity accesses including per-delivery revalidation",()=>{
    for(const size of [100,200]){
        let reads=0;
        const {notes,order}=records(policy,size);
        const observed=notes.map(note=>({...note,get id(){reads++;return note.id}}));
        const expected=policy.clearTargets(observed.map(note=>({key:String(note.id),app:"Mail",note})),"",order);
        reads=0;
        const result=policy.markUnread(observed,order,order,expected);
        assert.equal(Object.keys(result).length,0);
        assert.ok(reads<=12*observed.length,"identity reads: "+reads);
        assert.equal(Object.keys(order).length,size);
    }
});

function muteFixture() {
    const calls=[], center={setAppMuted(app,muted){calls.push(["old",app,muted]);}};
    const scope={center,selectedApp:"Mail",selectedMuteEligible:true,selectedMuted:false,
        mutedApps:[],searchOpen:false,visible:true,Policy:{mutedAppLimit:32},
        history:{apps:{Mail:1,Chat:1}},Qt:{TabFocusReason:1},
        muteButton:{activeFocus:true},searchButton:{forceActiveFocus(){}}};
    scope.page=scope;
    const names=["muteIntent","sameMuteIntent","toggleSelectedMute"].filter(n=>qml.includes("    function "+n+"("));
    const funcs=names.map(n=>{const start=qml.indexOf("    function "+n+"(");return qml.slice(start,qml.indexOf("\n    }",start)+6);}).join("\n");
    Object.assign(scope,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"}}")(scope));
    const start=qml.indexOf('            id: muteButton');
    const end=qml.indexOf('\n        }',start);
    assert.ok(start>=0 && end>start);
    const button=qml.slice(start,end);
    const b={page:scope,heldIntent:null};
    Object.defineProperty(b,"currentIntent",{get:()=>scope.muteIntent?scope.muteIntent():null});
    const handler=name=>{
        const m=button.match(new RegExp("^            on"+name+": (.*)$","m"));
        if(!m)return ()=>{};
        const body=m[1]==="{"?button.slice(m.index+m[0].length,button.indexOf("\n            }",m.index)):m[1];
        return ()=>new Function("s","with(s){"+body+"}")(b);
    };
    return {scope,calls,press:handler("Pressed"),change:handler("CurrentIntentChanged"),
        cancel:handler("Canceled"),click:handler("Clicked")};
}
test("held app mute does not follow a different selected app",()=>{
    const {scope,calls,press,change,click}=muteFixture();
    press();scope.selectedApp="Chat";change();click();
    assert.deepEqual(calls,[]);
    press();click();assert.deepEqual(calls,[["old","Chat",true]]);
});
test("retired app mute stays retired after selection returns",()=>{
    const {scope,calls,press,change,click}=muteFixture();
    press();scope.selectedApp="Chat";change();scope.selectedApp="Mail";change();click();
    assert.deepEqual(calls,[]);
});
test("a held mute cannot invert a newer mute state or use a new provider",()=>{
    for(const mutate of [s=>{s.selectedMuted=true;s.mutedApps=["Mail"];},
        s=>{s.center={setAppMuted(){throw Error("replacement provider used")}};}]){
        const {scope,calls,press,change,click}=muteFixture();
        press();mutate(scope);change();click();assert.deepEqual(calls,[]);
    }
});
test("focus transfer before unmute rechecks app, provider and desired state",()=>{
    for(const mutate of [s=>{s.selectedApp="Chat";},s=>{s.center={setAppMuted(){throw Error("replacement provider used")}};},
        s=>{s.selectedMuted=false;},s=>{s.searchOpen=true;},s=>{s.selectedMuteEligible=false;}]){
        const {scope,calls,click}=muteFixture();
        scope.selectedMuted=true;scope.mutedApps=["Mail"];scope.history.apps={};
        scope.searchButton.forceActiveFocus=()=>mutate(scope);
        click();assert.deepEqual(calls,[]);
    }
});
test("unmuting an empty group still moves focus and targets the captured app",()=>{
    const {scope,calls,click}=muteFixture();
    let focused=0;scope.selectedMuted=true;scope.mutedApps=["Mail"];scope.history.apps={};
    scope.searchButton.forceActiveFocus=()=>focused++;
    click();assert.equal(focused,1);assert.deepEqual(calls,[["old","Mail",false]]);
});
