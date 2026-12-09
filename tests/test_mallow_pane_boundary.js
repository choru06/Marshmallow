// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../apps/native/qml/Marshmallow/Kit/MallowAdaptivePane.qml"),"utf8");
function fixture(){
    const s={structureReady:true,structureSettling:false,
        navMotion:{settles:0,settle(){this.settles++}},
        detailMotion:{settles:0,settle(){this.settles++}},
        structureTurn:{restarts:0,restart(){this.restarts++}}};
    const ctx=vm.createContext(s);
    for(const n of ["settleStructure","finishStructure"]){
        const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,n);vm.runInContext(m[0],ctx);
    }
    return s;
}
test("structural changes close the animation gate through the final layout turn",()=>{
    const s=fixture();s.settleStructure();
    assert.equal(s.structureSettling,true);
    assert.equal(s.navMotion.settles,1);assert.equal(s.detailMotion.settles,1);
    s.settleStructure();assert.equal(s.structureTurn.restarts,2);
    s.finishStructure();assert.equal(s.structureSettling,false);
    assert.equal(s.navMotion.settles,3);assert.equal(s.detailMotion.settles,3);
    s.finishStructure();assert.equal(s.navMotion.settles,3);
});
test("uninitialized layout does not start a clock",()=>{
    const s=fixture();s.structureReady=false;s.settleStructure();
    assert.equal(s.structureSettling,false);assert.equal(s.structureTurn.restarts,0);
});
test("ordinary logical page changes still use the existing momentum engine",()=>{
    assert.equal((qml.match(/animate: pane\.compact && !pane\.structureSettling/g)||[]).length,2);
    assert.equal((qml.match(/presentationActive: pane\.presentationActive/g)||[]).length,2);
    assert.ok(!/onDetailSelectedChanged: settleStructure/.test(qml));
});
