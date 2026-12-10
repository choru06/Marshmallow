// Execute the actual window-close and dialog-accept handlers against a small
// window/host double. The separate Qt test covers real focus and IME delivery.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Notes.qml'), 'utf8').replace(/\r\n/g, '\n');
const handlers = qml.slice(qml.indexOf('    onClosing:'), qml.indexOf('    NotesConfirmDialog {\n        id: replaceDialog'));
const closeHandler = handlers.match(/onClosing: function\(event\) \{([\s\S]*?)\n    \}/)?.[1]
    || handlers.match(/onClosing: event => ([^\n]+)/)[1];
const dialog = qml.slice(qml.indexOf('    NotesConfirmDialog {\n        id: closeDialog'), qml.indexOf('    MallowConfirmDialog {\n        id: switchDialog'));
const acceptHandler = dialog.match(/onAccepted: \{([\s\S]*?)\n        \}/)?.[1]
    || dialog.match(/onAccepted: ([^\n]+)/)[1];
function model() {
    const s = {
        noteId:'n1', revision:2, titleField:{text:'제목'}, editor:{text:'본문'},
        dirty:true, composing:false, closeConfirmed:false, closeSnapshot:null,
        dialogOpen:false, statusText:'', opened:0, clears:0, closes:0,
        qsTr:s=>s,
        clearCheckpoint(){s.clears++;return false;},
        closeDialog:{open(){s.opened++;s.dialogOpen=true;}},
        close(){if(s.requestClose())s.closes++;}
    };
    s.root=s;
    for(const name of ['captureCloseApproval','closeApprovalCurrent','acceptClose','handleWindowClosing']) {
        const match=qml.match(new RegExp('    function '+name+'\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}'));
        if(match)s[name]=new Function('s','with(s){return ('+match[0]+');}')(s);
    }
    s.requestClose=()=> {
        const event={accepted:true};
        new Function('s','event','with(s){'+closeHandler+'}')(s,event);
        return event.accepted;
    };
    s.accept=()=>new Function('s','with(s){'+acceptHandler+'}')(s);
    return s;
}
test('preedit blocks close before any modal or checkpoint change',()=>{
    const s=model();s.composing=true;
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,0);
    assert.equal(s.clears,0);
    assert.match(s.statusText,/입력/);
    s.composing=false;
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,1);
});
test('repeated close requests cannot reopen or replace the current approval',()=>{
    const s=model();assert.equal(s.requestClose(),false);
    const approval=s.closeSnapshot;
    s.editor.text+='!';
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,1);
    assert.equal(s.closeSnapshot,approval);
    s.accept();
    assert.equal(s.closes,0);
    assert.equal(s.clears,0);
});
test('one unchanged approval closes once even if checkpoint clear fails',()=>{
    const s=model();s.requestClose();s.accept();
    assert.equal(s.closes,1);
    assert.equal(s.clears,1);
    assert.equal(s.closeConfirmed,false);
    assert.equal(s.closeSnapshot,null);
    s.dialogOpen=false;
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,2);
    assert.equal(s.clears,1);
});
test('stale approval cannot discard changed body, title, identity, revision or preedit',()=>{
    for(const change of [
        s=>{s.editor.text+='!';},s=>{s.titleField.text+='!';},
        s=>{s.noteId='n2';},s=>{s.revision++;},
        s=>{s.composing=true;}
    ]){
        const s=model();s.requestClose();change(s);s.accept();
        assert.equal(s.closes,0);
        assert.equal(s.clears,0);
        assert.equal(s.closeConfirmed,false);
        assert.equal(s.closeSnapshot,null);
    }
});
test('window close consumes an approval even if composition starts',()=>{
    const s=model();s.requestClose();s.closeConfirmed=true;s.composing=true;
    assert.equal(s.requestClose(),false);
    assert.equal(s.closeConfirmed,false);
    assert.equal(s.closeSnapshot,null);
    assert.equal(s.clears,0);
});
test('another modal owns input; clean close remains best effort',()=>{
    const s=model();s.dialogOpen=true;
    assert.equal(s.requestClose(),false);
    assert.equal(s.opened,0);
    s.dirty=false;
    assert.equal(s.requestClose(),true);
    assert.equal(s.clears,1);
});
