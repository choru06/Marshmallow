// SPDX-License-Identifier: MIT
// Run the production QML transaction methods with synchronous property
// notifications (QML's delivery model), without claiming Qt runtime coverage.
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/Config.qml"),"utf8");

function fixture() {
    const later = [], writes = [], handlers = {};
    const s = {
        writeGate:{composing:false,transferring:false,completing:false,failing:false},
        pendingOptions:null,queuedOptions:null,pendingMessage:"",queuedMessage:"",
        pendingUndoGeneration:0,queuedUndoGeneration:0,pendingHistoryAction:"change",queuedHistoryAction:"change",
        pendingThemeUndoRecord:null,queuedThemeUndoRecord:null,pendingText:"",recoveringStore:false,failedText:"",
        settingsWritable:true,themeUndoRecord:null,durableThemeUndoRecord:null,coalescedThemeKey:"",
        undoMotionStack:[],redoMotionStack:[],memoDraft:null,memo:"",saveStatus:"",
        savedSnapshot:{value:null},themeComposition:{},
        durable:{flavour:"Strawberry",memo:"",textScale:1},
        SettingsSchema:{isObject:v=>!!v&&typeof v==="object",sameValue:(a,b)=>JSON.stringify(a)===JSON.stringify(b),
            quietOwnershipPatch:(_,v)=>v,normalizePatch:v=>v},
        ThemeCatalog:{appearance:()=>({}),themeUndoPatch:()=>({})},
        Motion:{snapshot:()=>({})},ThemeDraft:{settleSession:(a)=>a},
        saveStatusTimer:{restart(){},stop(){}},themeEditTimer:{restart(){},stop(){},running:false},
        Qt:{callLater:f=>later.push(f)},
        store:{text:()=>"",setText:v=>writes.push(JSON.parse(v)),reload(){}},
        propertyOptions:()=>s.durable,copyOptions:v=>({...v}),normalized:v=>v,
        applyOptions:v=>{s.durable=v;s.memo=v.memo;},showMessage(){},warn(){},scheduleBackup(){},
        optionsSaved:v=>{if(handlers.saved) handlers.saved(v);},
        optionsSaveFailed:()=>{if(handlers.failed) handlers.failed();},settingsCommitted(){},settingsSaveFailed(){}
    };
    s.config=s;
    Object.defineProperty(s,"savingSettings",{get:()=>!!(s.pendingOptions||s.queuedOptions||s.recoveringStore)});
    for (const key of ["pendingOptions","queuedOptions","pendingMessage","saveStatus"]) {
        let value=s[key];
        Object.defineProperty(s,key,{get:()=>value,set:next=>{if(next===value)return;value=next;if(handlers[key])handlers[key](next);},enumerable:true});
    }
    const ctx=vm.createContext(s);
    for(const name of ["currentOptions","flushOptions","finishSettingsWrite","failSettingsWrite","reloadStoreAfterFailure","finishStoreRecovery","setOptions","setOption"]){
        const m=source.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],ctx);
    }
    function drain(){for(let i=0;later.length&&i<30;i++)later.shift()();assert.equal(later.length,0);}
    return {s,handlers,writes,drain};
}
test("reentrant queue handoff retains the later snapshot and its own message",()=>{
    const {s,handlers,writes,drain}=fixture();
    handlers.pendingOptions=v=>{if(v&&v.flavour==="Mint"&&!v.memo){assert.equal(s.setOptions({memo:"successor"},"second"),true);}};
    assert.equal(s.setOptions({flavour:"Mint"},"first"),true);
    assert.equal(writes.length,1);
    assert.equal(writes[0].memo,"");
    assert.equal(s.pendingMessage,"first");
    assert.equal(s.queuedOptions.memo,"successor");
    s.finishSettingsWrite();drain();
    assert.equal(writes.length,2);
    assert.equal(writes[1].memo,"successor");
    assert.equal(s.pendingMessage,"second");
    s.finishSettingsWrite();drain();
    assert.equal(s.durable.memo,"successor");
});
test("successful terminal observer cannot dispatch until previous callback returns",()=>{
    const {s,handlers,writes,drain}=fixture();
    let once=true;
    handlers.saved=()=>{if(once){once=false;assert.equal(s.setOption("memo","next"),true);assert.equal(writes.length,1);}};
    s.setOption("flavour","Mint");s.finishSettingsWrite();drain();
    assert.equal(writes.length,2);
    assert.equal(writes[1].flavour,"Mint");
    assert.equal(writes[1].memo,"next");
});
test("failure rollback rejects nested half-state patches and permits terminal retry from durable data",()=>{
    const {s,handlers,writes,drain}=fixture();
    s.setOption("memo","failed");s.setOption("flavour","Mint");
    handlers.saveStatus=v=>{if(v==="failed")assert.equal(s.setOption("memo","half state"),false);};
    handlers.failed=()=>{assert.equal(s.setOption("memo","retry"),true);assert.equal(writes.length,1);};
    s.failSettingsWrite();drain();
    assert.equal(writes.length,2);
    assert.equal(writes[1].memo,"retry");
    assert.equal(writes[1].flavour,"Strawberry");
});
test("synchronous completion and duplicate terminal notifications do not retire the next write",()=>{
    const {s,handlers,writes,drain}=fixture();
    let first=true;
    s.store.setText=v=>{writes.push(JSON.parse(v));if(first){first=false;s.finishSettingsWrite();}};
    handlers.saved=()=>{if(writes.length===1)s.setOption("memo","queued in callback");};
    s.setOption("flavour","Mint");
    assert.equal(writes.length,1);
    s.finishSettingsWrite();
    assert.equal(s.queuedOptions.memo,"queued in callback");
    drain();
    assert.equal(writes.length,2);
    assert.equal(writes[1].memo,"queued in callback");
});
