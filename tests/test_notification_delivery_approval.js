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
        history:{apps:{Mail:1,Chat:1}},Qt:{TabFocusReason:1},muteGate:{active:false},
        searchButton:{forceActiveFocus(){}}};
    scope.page=scope;
    const names=["muteIntent","sameMuteIntent","muteIntentCurrent","toggleSelectedMute"].filter(n=>qml.includes("    function "+n+"("));
    const funcs=names.map(n=>{const start=qml.indexOf("    function "+n+"(");return qml.slice(start,qml.indexOf("\n    }",start)+6);}).join("\n");
    Object.assign(scope,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"}}")(scope));
    const button=qml.slice(qml.indexOf('            id: muteButton'),qml.indexOf('            id: markReadButton'));
    const b={page:scope,heldIntent:null,activeFocus:true};
    scope.muteButton=b;
    const handler=name=>{
        const m=button.match(new RegExp("^            on"+name+": (.*)$","m"));
        assert.ok(m,name);
        const body=m[1]==="{"?button.slice(m.index+m[0].length,button.indexOf("\n            }",m.index)):m[1];
        const invoke=new Function("s","with(s){"+body+"}");
        return ()=>invoke(b);
    };
    // Model QML's cached var binding and synchronous change notifications.
    let current=null, dependencies=null;
    const notify=handler("CurrentIntentChanged");
    const binding=button.match(/readonly property var currentIntent: (.*)/)[1];
    const evaluate=new Function("s","with(s){return "+binding+";}");
    function change() {
        b.visible=scope.visible&&!scope.searchOpen&&scope.selectedMuteEligible;
        b.enabled=scope.selectedMuted||scope.mutedApps.length<scope.Policy.mutedAppLimit;
        const next=[b.visible,b.enabled,scope.center,scope.selectedApp,scope.selectedMuted];
        if(dependencies&&next.every((v,i)=>v===dependencies[i]))return;
        dependencies=next;
        const previous=current;current=evaluate(b);
        if(previous!==current)notify();
    }
    Object.defineProperty(b,"currentIntent",{get:()=>current});
    const invoke=name=>{const fn=handler(name);return ()=>{change();fn();};};
    change();
    return {scope,b,calls,press:invoke("Pressed"),change,cancel:invoke("Canceled"),click:invoke("Clicked")};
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

test("app mute retires an equivalent scope restored during focus transfer",()=>{
    const {scope,calls,change,click}=muteFixture();
    scope.selectedMuted=true;scope.mutedApps=["Mail","Chat"];scope.history.apps={};
    scope.searchButton.forceActiveFocus=()=>{scope.selectedApp="Chat";change();scope.selectedApp="Mail";change();};
    click();assert.deepEqual(calls,[]);
});
test("app mute cannot resume after its provider changes and returns during focus transfer",()=>{
    const {scope,calls,change,click}=muteFixture();
    scope.selectedMuted=true;scope.mutedApps=["Mail"];scope.history.apps={};
    const owner=scope.center;
    scope.searchButton.forceActiveFocus=()=>{scope.center={};change();scope.center=owner;change();};
    click();assert.deepEqual(calls,[]);
});
test("resetting a held app mute cannot synchronously activate it again",()=>{
    const {b,calls,press,click}=muteFixture();
    press();let value=b.heldIntent,nested=false;
    Object.defineProperty(b,"heldIntent",{get:()=>value,set:next=>{
        value=next;if(next===null&&!nested){nested=true;click();}
    }});
    click();assert.deepEqual(calls,[["old","Mail",true]]);
});
test("app mute cannot dispatch a restored scope after clearing its held intent",()=>{
    const {scope,b,calls,press,change,click}=muteFixture();
    press();let value=b.heldIntent,nested=false;
    Object.defineProperty(b,"heldIntent",{get:()=>value,set:next=>{
        value=next;if(next===null&&!nested){nested=true;scope.selectedApp="Chat";change();scope.selectedApp="Mail";change();}
    }});
    click();assert.deepEqual(calls,[]);
});
test("focus and provider observers cannot reenter app mute dispatch",()=>{
    const {scope,b,calls,click}=muteFixture();
    scope.selectedMuted=true;scope.mutedApps=["Mail"];scope.history.apps={};
    let focused=false,called=false;
    scope.searchButton.forceActiveFocus=()=>{if(!focused){focused=true;scope.toggleSelectedMute(b.currentIntent);}};
    const original=scope.center.setAppMuted;
    scope.center.setAppMuted=(...args)=>{original(...args);if(!called){called=true;click();}};
    click();assert.deepEqual(calls,[["old","Mail",false]]);
});
test("unchanged app intent survives unrelated mute changes below the limit",()=>{
    const {scope,calls,press,change,click}=muteFixture();
    press();scope.mutedApps=["Chat"];change();click();assert.deepEqual(calls,[["old","Mail",true]]);
});
test("clearing the held intent cannot reenter the page mute function directly",()=>{
    const {scope,b,calls,press,click}=muteFixture();
    press();let value=b.heldIntent,nested=false;
    Object.defineProperty(b,"heldIntent",{get:()=>value,set:next=>{
        value=next;if(next===null&&!nested){nested=true;scope.toggleSelectedMute(b.currentIntent);}
    }});
    click();assert.deepEqual(calls,[["old","Mail",true]]);
});

function clearFixture() {
    const clearPolicy=Object.assign({},policy,new Function(read("NotificationPolicy.js").replace(/^\.pragma library\s*/m,"")+"\nreturn {sameClearTarget};")());
    const calls=[],scope={center:{},selectedApp:"",visible:true,searchOpen:false,unreadOnly:false,
        Policy:clearPolicy,clearGate:{dismissing:false}};
    const refresh=()=>scope.clearScope={owner:scope.center,app:scope.selectedApp,
        available:scope.visible&&!scope.searchOpen&&!scope.unreadOnly&&!!scope.center};
    refresh();
    const n1={...one.note,dismiss(){calls.push(1);scope.clearTargets=scope.clearTargets.filter(x=>x.key!==one.key);}},
        n2={...two.note,dismiss(){calls.push(2);scope.clearTargets=scope.clearTargets.filter(x=>x.key!==two.key);}};
    scope.clearTargets=[{...one,note:n1},{...two,note:n2}];
    const approved=scope.clearTargets.slice(),expected=scope.clearScope;
    const names=["clearScopeCurrent","clearSelection"].filter(n=>qml.includes("    function "+n+"("));
    const funcs=names.map(n=>{const start=qml.indexOf("    function "+n+"(");return qml.slice(start,qml.indexOf("\n    }",start)+6);}).join("\n");
    Object.assign(scope,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"}}")(scope));
    const b={page:scope,Policy:clearPolicy,armed:false,confirmedTargets:[],confirmedScope:null,
        confirmationGate:{active:false},disarm:{running:false,restart(){this.running=true},stop(){this.running=false}},
        resetConfirmation(){this.armed=false;this.confirmedTargets=[];this.confirmedScope=null;this.disarm.stop();}};
    const button=qml.slice(qml.indexOf('                id: clearButton'));
    const start=button.indexOf("                onClicked: {")+"                onClicked: {".length;
    const body=button.slice(start,button.indexOf("\n                }",start));
    b.resetConfirmation=b.resetConfirmation.bind(b);
    const click=()=>new Function("s","with(s){"+body+"}")(b);
    return {scope,calls,approved,expected,refresh,n1,n2,b,click};
}
test("bulk clear stops when a dismissal changes the mode, scope or provider",()=>{
    for(const change of [s=>s.searchOpen=true,s=>s.unreadOnly=true,s=>s.visible=false,
        s=>s.center={},s=>s.selectedApp="Chat"]){
        const {scope,calls,approved,expected,refresh,n1}=clearFixture();
        const first=n1.dismiss;
        n1.dismiss=()=>{first();change(scope);refresh();};
        scope.clearSelection(approved,expected);
        assert.deepEqual(calls,[1]);
    }
});
test("bulk clear cannot dispatch after its confirmation scope was replaced",()=>{
    const {scope,calls,approved,expected,refresh}=clearFixture();
    scope.center={};refresh();
    scope.clearSelection(approved,expected);
    assert.deepEqual(calls,[]);
});
test("reset confirmation observer cannot dispatch a stale deletion",()=>{
    const {scope,calls,refresh,b,click}=clearFixture();
    click();assert.equal(b.armed,true);
    const reset=b.resetConfirmation;
    b.resetConfirmation=()=>{reset();scope.center={};refresh();};
    click();
    assert.deepEqual(calls,[]);
});
test("a nested bulk clear cannot enter an active deletion",()=>{
    const {scope,calls,approved,expected,n1}=clearFixture();
    const first=n1.dismiss;
    n1.dismiss=()=>{first();scope.clearSelection(scope.clearTargets.slice(),expected);assert.deepEqual(calls,[1]);};
    scope.clearSelection(approved,expected);
    assert.deepEqual(calls,[1,2]);
});
test("a normal confirmed clear dismisses each original delivery once",()=>{
    const {calls,b,click}=clearFixture();
    click();assert.equal(b.armed,true);
    click();assert.deepEqual(calls,[1,2]);assert.equal(b.armed,false);
});
test("replacement during a dismissal is skipped without deleting the new delivery",()=>{
    const {scope,calls,approved,expected,n1}=clearFixture();
    const first=n1.dismiss;
    n1.dismiss=()=>{first();scope.clearTargets=[{...approved[1],revision:999}];};
    scope.clearSelection(approved,expected);
    assert.deepEqual(calls,[1]);
});
test("a confirmation cannot transfer to another provider with identical deliveries",()=>{
    const {scope,calls,b,click,refresh}=clearFixture();
    click();assert.equal(b.armed,true);
    scope.center={};refresh();
    click();assert.deepEqual(calls,[]);assert.equal(b.armed,true);
    click();assert.deepEqual(calls,[1,2]);
});
test("bulk clear cannot resume after the scope changes and returns during a dismissal",()=>{
    const {scope,calls,approved,expected,refresh,n1}=clearFixture();
    const first=n1.dismiss;
    n1.dismiss=()=>{first();scope.searchOpen=true;refresh();scope.searchOpen=false;refresh();};
    scope.clearSelection(approved,expected);
    assert.deepEqual(calls,[1]);
});

function readFixture() {
    const calls=[],owner={markRead(t){calls.push(["old",t]);}},replacement={markRead(t){calls.push(["new",t]);}};
    const scope={center:owner,selectedApp:"Mail",visible:true,readAvailable:true,searchOpen:false,unreadOnly:false,
        unreadTargets:[one],Policy:policy,readGate:{active:false},Qt:{TabFocusReason:1},
        markReadButton:{activeFocus:false},searchField:{text:"meeting",inputMethodComposing:false,forceActiveFocus(){}},
        unreadToggle:{visible:true,forceActiveFocus(){}},searchButton:{forceActiveFocus(){}}};
    const b={page:scope,pressedTargets:null,pressedIntent:null,activationGate:{active:false}};
    scope.markReadButton=b;b.activeFocus=false;
    const binding=qml.match(/    readonly property var readScope: (\(\{[\s\S]*?\}\))/);
    const changed=qml.match(/    onReadScopeChanged: \{([\s\S]*?)\n    \}/);
    const evaluate=binding&&new Function("s","with(s){return "+binding[1]+";}");
    const notify=changed&&new Function("s","with(s){"+changed[1]+"}");
    const refresh=()=>{if(evaluate){scope.readScope=evaluate(scope);notify(scope);}};
    refresh();
    const names=["readScopeCurrent","markSelectionRead"].filter(n=>qml.includes("    function "+n+"("));
    const funcs=names.map(n=>{const start=qml.indexOf("    function "+n+"(");return qml.slice(start,qml.indexOf("\n    }",start)+6);}).join("\n");
    Object.assign(scope,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"}}")(scope));
    const button=qml.slice(qml.indexOf('            id: markReadButton'),qml.indexOf('            id: searchButton'));
    const handler=name=>{
        const m=button.match(new RegExp("^            on"+name+": (.*)$","m"));
        assert.ok(m,name);
        const body=m[1]==="{"?button.slice(m.index+m[0].length,button.indexOf("\n            }",m.index)):m[1];
        const invoke=new Function("s","with(s){"+body+"}");
        return ()=>invoke(b);
    };
    return {scope,b,calls,owner,replacement,refresh,press:handler("Pressed"),cancel:handler("Canceled"),click:handler("Clicked")};
}
test("held bulk acknowledgement cannot transfer to another provider with identical deliveries",()=>{
    const {scope,calls,replacement,refresh,press,click}=readFixture();
    press();scope.center=replacement;refresh();click();assert.deepEqual(calls,[]);
    press();click();assert.deepEqual(calls,[["new",[one]]]);
});
test("held bulk acknowledgement cannot transfer from one app to all apps with identical deliveries",()=>{
    const {scope,calls,refresh,press,click}=readFixture();
    press();scope.selectedApp="";refresh();click();assert.deepEqual(calls,[]);
});
test("held bulk acknowledgement stays retired after the app scope returns",()=>{
    const {scope,calls,refresh,press,click}=readFixture();
    press();scope.selectedApp="";refresh();scope.selectedApp="Mail";refresh();click();assert.deepEqual(calls,[]);
});
test("search text changes retire held bulk acknowledgement even when both queries match",()=>{
    const {scope,calls,refresh,press,click}=readFixture();
    scope.searchOpen=true;refresh();press();scope.searchField.text="mail";refresh();click();assert.deepEqual(calls,[]);
});
test("read mode, hidden interval and input composition retire held acknowledgement",()=>{
    for(const mutate of [s=>s.unreadOnly=true,s=>s.visible=false,s=>s.searchField.inputMethodComposing=true]){
        const {scope,calls,refresh,press,click}=readFixture();
        scope.searchOpen=true;refresh();press();mutate(scope);refresh();click();assert.deepEqual(calls,[]);
    }
});
test("focus transfer cannot dispatch stale bulk acknowledgement to a changed scope or provider",()=>{
    const run=mutate=>{
        const {scope,b,calls,refresh,click}=readFixture();
        scope.searchOpen=true;refresh();b.activeFocus=true;
        scope.searchField.forceActiveFocus=()=>mutate(scope,refresh);
        click();return calls.length;
    };
    assert.equal(run(()=>{}),1);
    assert.equal(run(s=>s.unreadTargets=[two]),0);
    assert.equal(run((s,r)=>{s.center={markRead(){throw Error("new provider used")}};r();}),0);
    assert.equal(run((s,r)=>{s.readAvailable=false;r();}),0);
});
test("focus transfer retires acknowledgement when an equivalent scope changes or returns",()=>{
    for(const mutate of [(s,r)=>{s.selectedApp="";r();},(s,r)=>{s.searchField.text="mail";r();},
        (s,r)=>{s.selectedApp="";r();s.selectedApp="Mail";r();}]){
        const {scope,b,calls,refresh,click}=readFixture();
        scope.searchOpen=true;refresh();b.activeFocus=true;
        scope.searchField.forceActiveFocus=()=>mutate(scope,refresh);
        click();assert.deepEqual(calls,[]);
    }
});
test("nested focus or provider callback cannot dispatch bulk acknowledgement twice",()=>{
    const {scope,b,calls,owner,click}=readFixture();
    b.activeFocus=true;let nested=false;
    scope.searchButton.forceActiveFocus=()=>{if(!nested){nested=true;click();}};
    const original=owner.markRead;let inside=false;
    owner.markRead=t=>{original(t);if(!inside){inside=true;click();}};
    click();assert.deepEqual(calls,[["old",[one]]]);
});
test("fresh direct activation and unchanged press still acknowledge current deliveries",()=>{
    const {calls,press,click}=readFixture();
    press();click();click();assert.deepEqual(calls,[["old",[one]],["old",[one]]]);
});
test("held acknowledgement still rejects replacement deliveries",()=>{
    const {scope,calls,press,click}=readFixture();
    press();scope.unreadTargets=[two];click();assert.deepEqual(calls,[]);
});
test("resetting a held acknowledgement cannot synchronously activate it again",()=>{
    const {b,calls,press,click}=readFixture();
    press();
    const key=qml.includes("property var pressedIntent: null")?"pressedIntent":"pressedTargets";
    let value=b[key],nested=false;
    Object.defineProperty(b,key,{get:()=>value,set:next=>{
        value=next;if(next===null&&!nested){nested=true;click();}
    }});
    click();assert.deepEqual(calls,[["old",[one]]]);
});
