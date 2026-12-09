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
