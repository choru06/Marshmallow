// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../apps/native/qml/CalculatorHistory.qml"),"utf8");
function fixture() {
    const s={historyGeneration:0,entries:[{id:1}],visible:true,clearApproval:null,clearStatus:"",clears:0,
        qsTr(v){return v},confirmClear:{visible:false,open(){this.visible=true}},
        clearRequested(){s.clears++}};
    const ctx=vm.createContext(s);
    for(const n of ["clearIntent","validClearIntent","askClear","finishClear"]){
        const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,n);vm.runInContext(m[0],ctx);
    }
    const handler=qml.match(/    onEntriesChanged: \{([^]*?)\n    \}/)[1];
    s.change=entries=>{s.entries=entries;vm.runInContext(handler,ctx)};
    return s;
}
test("approval is bound to the observed generation, not just the record count",()=>{
    for(const entries of [[],[{id:2}],[{id:1},{id:2}],[{id:1}]]){
        const s=fixture(),a=s.clearIntent();
        assert.equal(s.askClear(a),true);
        s.change(entries);
        assert.equal(s.validClearIntent(a),false);
        assert.equal(s.finishClear(),false);
        assert.equal(s.clears,0);
    }
});
test("hidden, empty, stale or duplicate approvals cannot clear anything",()=>{
    const s=fixture(),a=s.clearIntent();
    s.visible=false;assert.equal(s.askClear(a),false);
    s.visible=true;s.change([]);assert.equal(s.askClear(s.clearIntent()),false);
    s.change([{id:2}]);assert.equal(s.askClear(a),false);
    assert.equal(s.askClear(s.clearIntent()),true);
    assert.equal(s.askClear(s.clearIntent()),false);
    assert.equal(s.finishClear(),true);
    assert.equal(s.finishClear(),false);
    assert.equal(s.clears,1);
});
