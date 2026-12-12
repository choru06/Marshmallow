'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../qml/ReferenceBoard.qml'), 'utf8');

function fixture() {
    const s = {
        selectedId: '', cards: [{id:'a', revision:1, groupName:'old', x:20, y:30, size:240},
            {id:'b', revision:1, groupName:'other', x:10, y:10, size:240}],
        groupField:{text:'', inputMethodComposing:false}, editable:true,
        groupDraftScope:'', groupDraftBase:'', calls:[], reject:false,
        get selected() { return this.cards.find(r=>r.id===this.selectedId)||{}; },
        get groupDraftDirty() { return this.groupField.text!==this.groupDraftBase; },
        get groupDraftConflict() { return this.groupDraftScope!=='' &&
            this.groupDraftScope===this.groupScope(this.selected) &&
            (this.selected.groupName||'')!==this.groupDraftBase; },
        get groupApplyReady() { return this.editable && !!this.selected.id &&
            this.groupDraftScope===this.groupScope(this.selected) && this.groupDraftDirty &&
            !this.groupDraftConflict && !this.groupField.inputMethodComposing; }
    };
    s.host = {activeBoard:'one', editBoardCard(id,revision,x,y,size,groupName) {
        s.calls.push({id,revision,x,y,size,groupName});
        if (s.reject) return false;
        s.cards = s.cards.map(r=>r.id===id?{...r,revision:r.revision+1,x,y,size,groupName:groupName.trim()}:r);
        if (s.syncGroupDraft) s.syncGroupDraft();
        return true;
    }};
    for (const name of ['select','edit','resizeCard','groupScope','syncGroupDraft','applyGroup']) {
        const m = source.match(new RegExp('^    function '+name+'\\([^\\n]*\\) \\{[\\s\\S]*?^    \\}', 'm'));
        if (m) s[name]=Function('state','with(state){return ('+m[0]+').apply(state,Array.prototype.slice.call(arguments,1));}').bind(null,s);
    }
    s.observe = function(row) {
        this.cards=this.cards.map(r=>r.id===row.id?row:r);
        if (this.syncGroupDraft) this.syncGroupDraft();
    };
    s.apply = function() {
        return this.applyGroup ? this.applyGroup() :
            this.edit(this.selected,this.selected.x,this.selected.y,this.selected.size,this.groupField.text);
    };
    s.select('a');
    return s;
}

test('reselecting a card and geometry edits preserve pending group input',()=>{
    const s=fixture();
    s.groupField.text='draft';
    s.select('a');
    assert.equal(s.groupField.text,'draft');
    s.resizeCard(40);
    assert.equal(s.groupField.text,'draft');
    assert.equal(s.selected.groupName,'old');
    assert.equal(s.selected.size,280);
    assert.equal(s.apply(),true);
    assert.equal(s.calls.at(-1).revision,2);
    assert.equal(s.selected.groupName,'draft');
    assert.equal(s.selected.size,280);
    assert.equal(s.groupDraftDirty,false);
});

test('clean editor follows external group updates, dirty editor refuses overwrite',()=>{
    const s=fixture();
    s.observe({...s.selected,revision:2,groupName:'new'});
    assert.equal(s.groupField.text,'new');
    s.groupField.text='draft';
    s.observe({...s.selected,revision:3,groupName:'external'});
    assert.equal(s.groupField.text,'draft');
    assert.equal(s.groupDraftConflict,true);
    assert.equal(s.apply(),false);
    assert.equal(s.calls.length,0);
    s.syncGroupDraft(true);
    assert.equal(s.groupField.text,'external');
    assert.equal(s.groupDraftConflict,false);
    assert.equal(s.groupDraftDirty,false);
});

test('IME and a failed commit cannot erase input or write stale data',()=>{
    const s=fixture();
    s.groupField.text='한';
    s.groupField.inputMethodComposing=true;
    s.resizeCard(40);
    assert.equal(s.groupField.text,'한');
    assert.equal(s.apply(),false);
    assert.equal(s.calls.length,1);
    s.groupField.inputMethodComposing=false;
    s.reject=true;
    assert.equal(s.apply(),false);
    assert.equal(s.groupField.text,'한');
    assert.equal(s.groupDraftDirty,true);
    s.reject=false;
    assert.equal(s.apply(),true);
    assert.equal(s.groupDraftDirty,false);
});

test('selection and board changes cannot transfer a draft to another card',()=>{
    const s=fixture();
    s.groupField.text='draft';
    s.select('b');
    assert.equal(s.groupField.text,'other');
    assert.equal(s.apply(),false);
    s.groupField.text='other draft';
    s.host.activeBoard='two';
    s.syncGroupDraft();
    assert.equal(s.groupField.text,'other');
    assert.equal(s.apply(),false);
    s.select('');
    assert.equal(s.groupField.text,'');
    assert.equal(s.groupDraftScope,'');
});

test('successful normalized text is read back, no-op does not submit',()=>{
    const s=fixture();
    assert.equal(s.apply(),false);
    assert.equal(s.calls.length,0);
    s.groupField.text='  new  ';
    assert.equal(s.apply(),true);
    assert.equal(s.groupField.text,'new');
    assert.equal(s.groupDraftBase,'new');
    assert.equal(s.apply(),false);
    assert.equal(s.calls.length,1);
});
