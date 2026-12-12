// Execute actual QML functions and accept/closed handlers; the native Qt
// integration additionally exercises popup lifetime and real keyboard input.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {test}=require('node:test');
const qml=fs.readFileSync(path.join(__dirname,'../qml/PlanningDiscardDialog.qml'),'utf8');
const funcs=qml.slice(qml.indexOf('    function closeDecision'),qml.indexOf('    onAccepted:'));
const accepted=qml.match(/    onAccepted: ([^\n]+)/)[1];
const closed=qml.match(/    onClosed: \{([\s\S]*?)\n    \}/)?.[1]
    ||qml.match(/    onClosed: ([^\n]+)/)[1];
function model(){
    const focus={visible:true,enabled:true,restored:0,forceActiveFocus(){this.restored++;}};
    const s={closeApproved:false,closeSnapshot:null,priorFocus:null,visible:false,opened:0,closed:0,queue:[],
        editor:{visible:true,dirty:true,composing:false,revision:1,draftGeneration:1,currentDraft:'draft',focused:0,
            focusEditor(){this.focused++;}},
        open(){s.opened++;s.visible=true;},
        Qt:{callLater(fn){s.queue.push(fn);}},
        ownerWindow:{visible:true,activeFocusItem:focus,close(){if(s.requestClose()){s.closed++;this.visible=false;}}}};
    s.guard=s;
    const names=[...funcs.matchAll(/    function (\w+)\(/g)].map(m=>m[1]);
    Object.assign(s,new Function('s','with(s){'+funcs+';return {'+names.join(',')+'};}')(s));
    s.requestClose=()=>{const event={accepted:true};s.intercept(event);return event.accepted;};
    s.accept=()=>new Function('s','with(s){'+accepted+'}')(s);
    s.finish=()=>{s.visible=false;new Function('s','with(s){'+closed+'}')(s);};
    s.flush=()=>{while(s.queue.length)s.queue.shift()();};
    return s;
}
test('composition or an open confirmation always wins over an approval',()=>{
    const s=model();
    for(const a of [true,false])for(const b of [true,false])for(const c of [true,false])for(const d of [true,false])
        assert.equal(s.closeDecision(a,b,c,d),b||d?'wait':a?'close':c?'confirm':'close');
});
test('approval is consumed once only for the unchanged draft',()=>{
    const s=model();
    assert.equal(s.requestClose(),false);
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,1);
    s.accept();s.finish();s.flush();
    assert.equal(s.closed,1);
    assert.equal(s.closeApproved,false);
    assert.equal(s.closeSnapshot,null);
    s.ownerWindow.visible=true;
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,2);
});
test('a changed draft cannot be accepted through a stale confirmation',()=>{
    for(const change of [s=>s.editor.currentDraft+='!',s=>s.editor.revision++,s=>s.editor.draftGeneration++,s=>s.editor.composing=true]){
        const s=model();s.requestClose();change(s);s.accept();s.finish();s.flush();
        assert.equal(s.closed,0);
        assert.equal(s.closeApproved,false);
        assert.equal(s.closeSnapshot,null);
    }
});
test('a valid acceptance is revalidated after the asynchronous close animation',()=>{
    for(const change of [s=>s.editor.currentDraft+='!',s=>s.editor.revision++,s=>s.editor.draftGeneration++,s=>s.editor.composing=true]){
        const s=model();s.requestClose();s.accept();s.finish();change(s);s.flush();
        assert.equal(s.closed,0);
        assert.equal(s.closeApproved,false);
        assert.equal(s.closeSnapshot,null);
    }
});
test('an old deferred callback never consumes a new confirmation',()=>{
    const s=model();s.requestClose();s.accept();s.finish();
    s.editor.currentDraft='replacement';
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,2);
    s.flush();
    assert.equal(s.closed,0);
    assert.equal(s.visible,true);
    s.accept();s.finish();s.flush();
    assert.equal(s.closed,1);
});
test('cancel restores the original focus but not a replacement editor session',()=>{
    for(const replacement of [false,true]){
        const s=model();s.requestClose();s.finish();
        if(replacement)s.editor.draftGeneration++;
        s.flush();
        assert.equal(s.closed,0);
        assert.equal(s.ownerWindow.activeFocusItem.restored,replacement?0:1);
        assert.equal(s.closeSnapshot,null);
    }
});
test('a retired window never receives another deferred close',()=>{
    const s=model();s.requestClose();s.accept();s.finish();s.ownerWindow.visible=false;s.flush();
    assert.equal(s.closed,0);
    assert.equal(s.closeApproved,false);
    assert.equal(s.closeSnapshot,null);
});
