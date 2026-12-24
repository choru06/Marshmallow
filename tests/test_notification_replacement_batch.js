// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/NotifyCenter.qml"),"utf8");
function fixture(){
    const first={id:1,tracked:true,urgency:1,transient:true},second={id:2,tracked:true};
    const observed=[],queue=new Set();
    const s={server:{trackedNotifications:{values:[first,second]}},updateBatch:{pending:new Set()},
        present(note){observed.push({note,urgency:note.urgency})},flushPopupExpirations(){},
        Qt:{callLater(fn){queue.add(fn)}}};
    s.center=s;
    const names=["noteUpdated","enqueueNote","flushNoteUpdates","watchActionLabels"];
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"};}")(s));
    function flush(){const batch=[...queue];queue.clear();for(const fn of batch)fn();}
    return {s,first,second,observed,flush,queue};
}
test("one note update batch observes final fields and latest delivery order",()=>{
    const {s,first,second,observed,flush,queue}=fixture();
    s.noteUpdated(first);s.noteUpdated(second);first.urgency=2;s.noteUpdated(first);
    assert.equal(observed.length,0);assert.equal(queue.size,1);
    flush();assert.deepEqual(observed,[{note:second,urgency:undefined},{note:first,urgency:2}]);
    assert.equal(s.updateBatch.pending.size,0);
});
test("closed or replaced object cannot deliver through its recycled id",()=>{
    const {s,first,second,observed,flush}=fixture();
    s.noteUpdated(first);s.noteUpdated(second);
    const replacement={...first};
    s.server.trackedNotifications.values=[replacement,second];second.tracked=false;
    flush();assert.equal(observed.length,0);
    s.noteUpdated(replacement);flush();assert.equal(observed[0].note,replacement);
});
test("updates triggered during delivery belong to the next batch",()=>{
    const {s,first,second,observed,flush}=fixture();
    const original=s.present;
    s.present=note=>{original(note);if(note===first)s.noteUpdated(second);};
    s.noteUpdated(first);flush();assert.equal(observed.length,1);
    flush();assert.equal(observed.length,2);assert.equal(observed[1].note,second);
});

test("new arrivals share the batch even before the server inserts them",()=>{
    const {s,first,observed,flush}=fixture();
    const third={id:3,tracked:true};
    s.noteUpdated(first);
    s.enqueueNote(third);
    s.server.trackedNotifications.values.push(third);
    flush();
    assert.deepEqual(observed.map(x=>x.note),[first,third]);
});
test("reused action text signals are observed once and retired labels cannot redeliver",()=>{
    const {s,first,observed,flush}=fixture();
    const signal=()=>{
        const slots=new Set();
        return {slots,connect(fn){slots.add(fn)},disconnect(fn){slots.delete(fn)},emit(){for(const fn of slots)fn()}};
    };
    const action={textChanged:signal()}, next={textChanged:signal()}, watched=new Map();
    first.actions=[action];
    s.watchActionLabels(first,watched);
    s.watchActionLabels(first,watched);
    assert.equal(action.textChanged.slots.size,1);
    action.textChanged.emit();flush();
    assert.equal(observed.length,1);
    first.actions=[next];
    s.watchActionLabels(first,watched);
    assert.equal(action.textChanged.slots.size,0);
    action.textChanged.emit();flush();assert.equal(observed.length,1);
    next.textChanged.emit();flush();assert.equal(observed.length,2);
});

function historyFixture(){
    const policySource=fs.readFileSync(path.join(__dirname,"../companion-shell/NotificationPolicy.js"),"utf8");
    const Policy=new Function(policySource.replace(/^\.pragma library\s*$/m,"")+";return {expiredHistory,historyNewestFirst,retainedTimes,retentionExpired,nextRetentionDelay,retentionCheckInterval};")();
    const queue=new Set(),expired=[];
    const s={Policy,NotificationUrgency:{Critical:2},historyLimit:2,popups:[],arrived:{1:10,2:20},
        arrivalOrder:{1:1,2:2},readOrder:{},updateBatch:{pending:new Set(),flushing:false},
        server:{trackedNotifications:{values:[]}},Qt:{callLater(fn){queue.add(fn)}},flushPopupExpirations(){},
        retentionMinutes:0,retentionCheck:{interval:0,stop(){},restart(){}}};
    const note=id=>({id,tracked:true,urgency:1,expire(){expired.push(id);this.tracked=false;s.server.trackedNotifications.values=s.server.trackedNotifications.values.filter(n=>n!==this);}});
    const first=note(1),second=note(2),newest=note(3);
    s.server.trackedNotifications.values=[first,second,newest];
    Object.defineProperty(s,"list",{get:()=>Policy.historyNewestFirst(s.server.trackedNotifications.values,s.arrivalOrder)});
    s.present=n=>{s.arrivalOrder={...s.arrivalOrder,[n.id]:Math.max(...Object.values(s.arrivalOrder))+1};};
    s.center=s;
    const names=["pruneHistory","applyRetention","noteUpdated","enqueueNote","flushNoteUpdates"];
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"};}")(s));
    return {s,first,second,newest,expired,queue};
}
test("prune cannot expire an uncommitted arrival or replacement",()=>{
    const {s,first,newest,expired,queue}=historyFixture();
    // Same scheduling order as model notification preceding the delivery batch.
    s.Qt.callLater(s.pruneHistory);
    s.enqueueNote(newest);s.noteUpdated(first);
    const batch=[...queue];queue.clear();
    for(const fn of batch)fn();
    assert.deepEqual(expired,[]);
    s.pruneHistory();
    assert.deepEqual(expired,[2]);
    assert.deepEqual(s.list.map(n=>n.id),[1,3]);
});
test("a synchronous prune during a partially committed batch is deferred",()=>{
    const {s,first,newest,expired}=historyFixture();
    const present=s.present;
    s.present=note=>{present(note);if(note===first)s.pruneHistory();};
    s.noteUpdated(first);s.enqueueNote(newest);s.flushNoteUpdates();
    assert.deepEqual(expired,[]);
    s.pruneHistory();
    assert.deepEqual(expired,[2]);
});
test("retired pending object cannot block later cleanup",()=>{
    const {s,newest,expired,queue}=historyFixture();
    s.enqueueNote(newest);newest.tracked=false;
    s.server.trackedNotifications.values=s.server.trackedNotifications.values.filter(n=>n!==newest);
    s.pruneHistory();s.flushNoteUpdates();
    const batch=[...queue];queue.clear();for(const fn of batch)fn();
    assert.deepEqual(expired,[]);assert.equal(queue.size,0);
    assert.deepEqual(s.list.map(n=>n.id),[2,1]);
});

function expiryFixture(sourceText=source){
    const policySource=fs.readFileSync(path.join(__dirname,"../companion-shell/NotificationPolicy.js"),"utf8");
    const Policy=new Function(policySource.replace(/^\.pragma library\s*$/m,"")+";return {popupPlan,suppressedPopups};")();
    const queue=new Set(),expired=[];
    const s={Policy,NotificationUrgency:{Critical:2},effectiveQuiet:false,mutedApps:[],popups:[],
        arrived:{},arrivalOrder:{},nextArrival:0,updateBatch:{pending:new Set(),flushing:false,expiry:new Set(),expiring:false},
        server:{trackedNotifications:{values:[]}},Qt:{callLater(fn){queue.add(fn)}},
        refreshTemporaryQuiet(){},pruneHistory(){}};
    s.center=s;
    const names=["present","noteUpdated","enqueueNote","flushNoteUpdates","suppressOrdinaryPopups","queuePopupExpirations","flushPopupExpirations"];
    const available=names.filter(n=>sourceText.includes("    function "+n+"("));
    const funcs=available.map(n=>{const i=sourceText.indexOf("    function "+n+"(");return sourceText.slice(i,sourceText.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+available.join(",")+"};}")(s));
    const note=(id,transient=false,urgency=1)=>{
        const n={id,tracked:true,transient,urgency,appName:"App",expire(){
            expired.push(id);this.tracked=false;s.server.trackedNotifications.values=s.server.trackedNotifications.values.filter(v=>v!==this);
        }};
        s.server.trackedNotifications.values.push(n);return n;
    };
    const deliver=(id,transient=false,urgency=1)=>{const n=note(id,transient,urgency);s.enqueueNote(n);s.flushNoteUpdates();return n;};
    return {s,note,deliver,expired,queue};
}
test("a transient replacement survives provisional overflow in the same batch",()=>{
    const {s,note,deliver,expired}=expiryFixture();
    const old=deliver(1,true);
    deliver(2);deliver(3);deliver(4);
    const incoming=note(5);
    s.enqueueNote(incoming);
    s.noteUpdated(old);
    s.flushNoteUpdates();
    assert.equal(old.tracked,true);
    assert.equal(s.popups.includes(old),true);
    assert.deepEqual(expired,[]);
    assert.equal(s.popups.length,4);
});
test("only final unshown transient deliveries expire, once, after the batch",()=>{
    const {s,note,deliver,expired}=expiryFixture();
    const old=deliver(1,true);
    deliver(2);deliver(3);deliver(4);
    s.enqueueNote(note(5));s.noteUpdated(old);
    s.enqueueNote(note(6));s.enqueueNote(note(7));s.enqueueNote(note(8));s.enqueueNote(note(9));
    s.flushNoteUpdates();
    assert.deepEqual(expired,[1]);
    assert.equal(s.popups.includes(old),false);
    s.flushNoteUpdates();
    assert.deepEqual(expired,[1]);
});
test("quiet suppression waits for a pending replacement to settle",()=>{
    const {s,deliver,expired}=expiryFixture();
    const old=deliver(1,true);
    s.noteUpdated(old);
    s.effectiveQuiet=true;s.suppressOrdinaryPopups();
    assert.equal(old.tracked,true);
    old.urgency=2;s.noteUpdated(old);s.flushNoteUpdates();
    assert.deepEqual(expired,[]);
    assert.equal(s.popups.includes(old),true);
});
test("expiry callbacks cannot close another note whose new delivery is pending",()=>{
    const {s,note,deliver,expired}=expiryFixture();
    const a=deliver(1,true),b=deliver(2,true);
    deliver(3);deliver(4);
    const expire=a.expire;
    a.expire=function(){expire.call(a);b.urgency=2;s.noteUpdated(b);};
    s.enqueueNote(note(5));s.enqueueNote(note(6));
    s.flushNoteUpdates();
    assert.deepEqual(expired,[1]);
    assert.equal(b.tracked,true);
    s.flushNoteUpdates();
    assert.equal(s.popups.includes(b),true);
    assert.deepEqual(expired,[1]);
});
