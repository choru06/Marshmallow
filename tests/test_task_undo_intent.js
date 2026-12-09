// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/TasksWidget.qml"),"utf8");
function fixture(){
    const s={canUndo:true,undoItem:{id:"a"},undoGeneration:0,undoStack:[{item:{id:"a"}}],
        undoHeld:false,undoBusy:false,undoWindow:{running:false,start(){this.running=true},stop(){this.running=false}}};
    const ctx=vm.createContext(s);
    for(const n of ["undoIntent","undoIntentValid","refreshUndoWindow","expireUndo"]){
        const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,n);vm.runInContext(m[0],ctx);
    }
    return s;
}
test("only an untouched current undo record may be restored",()=>{
    const s=fixture(),a=s.undoIntent();assert.equal(s.undoIntentValid(a),true);
    s.undoGeneration++;s.undoItem={id:"b"};assert.equal(s.undoIntentValid(a),false);
    s.undoGeneration++;s.undoItem={id:"a"};assert.equal(s.undoIntentValid(a),false);
    const b=s.undoIntent();s.canUndo=false;assert.equal(s.undoIntentValid(b),false);
    s.undoGeneration++;s.canUndo=true;assert.equal(s.undoIntentValid(b),false);
    assert.equal(s.undoIntentValid(s.undoIntent()),true);
});
test("expiry and timer use the same held/saving guard",()=>{
    for(const held of [false,true])for(const busy of [false,true])for(const hasRecord of [false,true]){
        const s=fixture();s.undoHeld=held;s.undoBusy=busy;
        if(!hasRecord)s.undoStack=[];
        s.refreshUndoWindow();
        assert.equal(s.undoWindow.running,hasRecord&&!held&&!busy);
        s.expireUndo();
        assert.equal(s.undoStack.length,hasRecord&&(held||busy)?1:0);
    }
});
