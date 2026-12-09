// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../companion-shell/TextCountTool.qml"),"utf8");
function fixture(){
    const s={actionGeneration:0,actionAvailable:true,clearedText:"",clearedCursor:0,
        input:{text:"abc",cursorPosition:1,inputMethodComposing:false,clear(){this.text="";s.invalidateTransform()},forceActiveFocus(){}},
        transformResult:"ABC",transformMessage:"",transformSource:"abc",transformMode:"upper",
        Qt:{TabFocusReason:1},Quickshell:{clipboardText:"old"},qsTr:x=>x,
        TextTools:{transform(text){return text.toUpperCase()}}};
    Object.defineProperties(s,{canTransform:{get(){return s.actionAvailable&&!s.input.inputMethodComposing&&s.transformSource.length>0}},
        canCopyTransform:{get(){return s.canTransform&&!!s.transformResult}},
        canRestore:{get(){return s.clearedText.length>0&&s.input.text.length===0}}});
    const ctx=vm.createContext(s);
    for(const name of ["actionIntent","actionCurrent","forgetCleared","clearInput","restoreInput","invalidateTransform","previewTransform","copyTransform"]){
        const line=qml.match(new RegExp("^    function "+name+"\\([^\\n]*\\) \\{[^\\n]*\\} *$","m"));
        const block=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(line||block,name);vm.runInContext((line||block)[0],ctx);
    }
    return s;
}
test("edited then restored content still invalidates held destructive action",()=>{
    const s=fixture(),held=s.actionIntent();
    s.input.text="different";s.invalidateTransform();
    s.input.text="abc";s.invalidateTransform();
    assert.equal(s.clearInput(held),false);assert.equal(s.input.text,"abc");
    assert.equal(s.clearInput(s.actionIntent()),true);assert.equal(s.input.text,"");
    assert.equal(s.clearedText,"abc");
    assert.equal(s.restoreInput(held),false);
    assert.equal(s.restoreInput(s.actionIntent()),true);assert.equal(s.input.text,"abc");
});
test("copy cannot switch from one explicit preview to another during hold",()=>{
    const s=fixture(),held=s.actionIntent();
    s.transformSource="new";s.invalidateTransform();s.previewTransform(s.actionIntent());
    assert.equal(s.copyTransform(held),false);assert.equal(s.Quickshell.clipboardText,"old");
    assert.equal(s.copyTransform(s.actionIntent()),true);assert.equal(s.Quickshell.clipboardText,"NEW");
});
test("unavailable, composition and stale generations reject every action",()=>{
    for(const available of [false,true])for(const composing of [false,true])
    for(const stale of [false,true]){
        const s=fixture();s.actionAvailable=available;s.input.inputMethodComposing=composing;
        const held=s.actionIntent();if(stale)s.actionGeneration++;
        assert.equal(s.actionCurrent(held),available&&!composing&&!stale);
        if(!available||composing||stale){
            assert.equal(s.clearInput(held),false);assert.equal(s.restoreInput(held),false);
            assert.equal(s.previewTransform(held),false);assert.equal(s.copyTransform(held),false);
            assert.equal(s.input.text,"abc");assert.equal(s.Quickshell.clipboardText,"old");
        }
    }
});
