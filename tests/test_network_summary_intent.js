// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/NetworkInfoCard.qml"),"utf8");
function fixture(){
    const s={summaryReady:true,summaryPayload:"address-free old",summaryGeneration:0,summaryRetry:false,
        summaryCopied:false,summaryDispatching:false,Quickshell:{clipboardText:"untouched"}};
    const ctx=vm.createContext(s);
    for(const n of ["summaryIntent","copySummary"]){
        const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,n);vm.runInContext(m[0],ctx);
    }
    const changed=qml.match(/    onSummaryPayloadChanged: \{([^]*?)\n    \}/)[1];
    s.change=v=>{if(s.summaryPayload!==v){s.summaryPayload=v;vm.runInContext(changed,ctx)}};
    return s;
}
test("an updated or withdrawn report never inherits an old press or receipt",()=>{
    for(const value of ["address-free new",""])for(const revert of [false,true]){
        const s=fixture();assert.equal(s.copySummary(),true);
        assert.equal(s.summaryCopied,true);
        const intent=s.summaryIntent();s.change(value);if(revert)s.change(intent.payload);
        assert.equal(s.summaryCopied,false);
        assert.equal(s.copySummary(intent),false);
        assert.equal(s.Quickshell.clipboardText,"address-free old");
        assert.equal(s.summaryRetry,!!s.summaryPayload);
        if(s.summaryPayload){assert.equal(s.copySummary(),true);assert.equal(s.summaryCopied,true);}
    }
});
test("clipboard publication is single-dispatch and never certifies a changed report",()=>{
    const s=fixture();let writes=0;
    Object.defineProperty(s.Quickshell,"clipboardText",{set(v){
        writes++;assert.equal(v,"address-free old");
        assert.equal(s.copySummary(),false);
        s.change("address-free new");
    }});
    assert.equal(s.copySummary(),true);
    assert.equal(writes,1);assert.equal(s.summaryCopied,false);
    assert.equal(s.summaryDispatching,false);
});
test("unavailable observations never overwrite the clipboard",()=>{
    const s=fixture(),intent=s.summaryIntent();s.summaryReady=false;
    assert.equal(s.copySummary(intent),false);assert.equal(s.Quickshell.clipboardText,"untouched");
    s.summaryReady=true;s.change("");
    assert.equal(s.copySummary(),false);assert.equal(s.Quickshell.clipboardText,"untouched");
});
