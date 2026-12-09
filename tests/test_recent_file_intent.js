// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/RecentFilesCard.qml"),"utf8");
const js=fs.readFileSync(path.join(__dirname,"../companion-shell/RecentFileView.js"),"utf8").replace(/^\.pragma library\s*$/m,"");
function fixture(){
    const F=vm.createContext({});vm.runInContext(js,F);
    const s={openPresentation:true,generation:1,compact:false,expandedId:"",
        shownRows:[{id:"a",name:"model.blend",folder:"/work",canOpen:true}],
        openIntent:null,FileView:F};
    const ctx=vm.createContext(s);
    for(const n of ["targetIntent","validTarget","retainOpen"]){
        const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,n);vm.runInContext(m[0],ctx);
    }
    return s;
}
test("visible file intent cannot cross a hidden or changed target boundary",()=>{
    for(const kind of ["file","folder","name","path"]){
        const s=fixture(),a=s.targetIntent("a",kind);
        assert.equal(s.validTarget(a),true);
        s.openIntent=a;s.shownRows=[];s.retainOpen();
        assert.equal(s.openIntent,null);
        s.shownRows=[{id:"a",name:"model.blend",folder:"/work",canOpen:true}];
        assert.equal(s.openIntent,null);
        s.shownRows[0].name="new.blend";assert.equal(s.validTarget(a),false);
        s.shownRows[0].name="model.blend";s.generation++;
        assert.equal(s.validTarget(a),false);
        s.openPresentation=false;assert.equal(s.targetIntent("a",kind),null);
    }
});
test("compact visibility and file permission are validated at the destination",()=>{
    const s=fixture(),a=s.targetIntent("a","file");
    s.compact=true;assert.equal(s.validTarget(a),false);
    s.expandedId="a";assert.equal(s.validTarget(a),true);
    s.shownRows[0].canOpen=false;assert.equal(s.validTarget(a),false);
    assert.ok(s.targetIntent("a","folder"));
    assert.equal(s.targetIntent("a","shell"),null);
});
