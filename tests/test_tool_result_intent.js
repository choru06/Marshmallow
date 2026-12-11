// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/ToolResult.qml"), "utf8");
function fixture() {
    const snapshot = {value:"12.5 cm", detail:"길이", label:"복사", payload:"12.5"};
    const s = {copySnapshot:snapshot,copyRevision:0,copyHeld:false,copyInvalidated:false,
        copyDispatching:false,copyAdmission:null,copyNeedsRetry:false,heldCopy:null,writes:[],
        copyRequested(v){s.writes.push(v)}};
    const ctx=vm.createContext(s);
    for(const name of ["sameCopy","beginCopy","cancelCopy","finishCopy"]){
        const m=source.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],ctx);
    }
    const changed=source.match(/    onCopySnapshotChanged: \{([^]*?)\n    \}/)[1];
    s.change=value=>{s.copySnapshot=value;vm.runInContext(changed,ctx)};
    return s;
}
test("changed or temporarily withdrawn result invalidates every held copy",()=>{
    for(const key of ["value","detail","label","payload","null"])for(const revert of [false,true]){
        const s=fixture(),original=s.copySnapshot;
        s.beginCopy();
        s.change(key==="null"?null:{...original,[key]:"changed"});
        if(revert)s.change(original);
        assert.equal(s.finishCopy(),false);
        assert.equal(s.writes.length,0);
        assert.equal(s.copyNeedsRetry,!!s.copySnapshot);
        if(s.copySnapshot){
            s.beginCopy();assert.equal(s.finishCopy(),true);
            assert.equal(s.writes[0],s.copySnapshot.payload);
        }
    }
});
test("fresh keyboard, accessibility and pointer clicks dispatch exactly once",()=>{
    for(const mode of ["direct","held","cancel-new","reentrant"]){
        const s=fixture();
        if(mode==="held")s.beginCopy();
        if(mode==="cancel-new"){s.beginCopy();s.cancelCopy();}
        if(mode==="reentrant")s.copyRequested=v=>{s.writes.push(v);assert.equal(s.finishCopy(),false)};
        assert.equal(s.finishCopy(),true);assert.deepEqual(s.writes,["12.5"]);
    }
});
test("publication-time change blocks even a direct click",()=>{
    const s=fixture();
    let retry=false;
    Object.defineProperty(s,"copyNeedsRetry",{get(){return retry},set(v){
        retry=v;
        if(!v)s.change({...s.copySnapshot,payload:"99"});
    }});
    assert.equal(s.finishCopy(),false);assert.equal(s.writes.length,0);
});
