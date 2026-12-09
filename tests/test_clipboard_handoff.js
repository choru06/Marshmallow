// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ClipboardPasteGate.qml"),"utf8");
function fixture(){
    const s={allowed:true,eligibleValues:["fixture"],activeKey:"",shellFocused:true,target:"",expected:"",
        pending:false,handoff:null,arming:null,cancelling:false,armedAt:0,observedLoss:false,message:"",deadline:{restart(){},stop(){}},
        Quickshell:{clipboardText:"fixture",shellPath:s=>s},worker:{running:false,calls:[],start(args){this.calls.push(args);return true;}}};
    Object.defineProperty(s,"busy",{get:()=>s.pending||s.worker.running});
    const names=["eligible","arm","cancel","clipboardChanged","currentHandoff","check","armCurrent","historyChanged"].filter(n=>source.includes("    function "+n+"("));
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return n==="eligible"?source.slice(i,source.indexOf("\n",i)):source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    return s;
}
test("observed privacy, history, focus and clipboard loss cannot be undone during handoff",()=>{
    for(const reason of ["privacy","history","focus","clipboard"]){
        const s=fixture();assert.equal(s.arm("123","fixture"),true);
        let pending=s.pending;
        Object.defineProperty(s,"pending",{get:()=>pending,set:v=>{
            pending=v;if(v)return;
            if(reason==="privacy"){s.allowed=false;s.cancel("privacy");s.allowed=true}
            if(reason==="history"){s.eligibleValues=[];if(s.handoff&&!s.eligible(s.handoff.value))s.handoff.retired=true;s.eligibleValues=["fixture"]}
            if(reason==="focus"){s.activeKey="456";s.check();s.activeKey="123";s.check()}
            if(reason==="clipboard"){s.Quickshell.clipboardText="other";s.clipboardChanged("other");s.Quickshell.clipboardText="fixture";s.clipboardChanged("fixture")}
        }});
        s.shellFocused=false;s.activeKey="123";s.check();
        assert.equal(s.worker.calls.length,0,reason);assert.equal(s.expected,"");assert.equal(s.handoff,null);
    }
});
test("normal handoff dispatches exactly once and clears the private text",()=>{
    const s=fixture();assert.equal(s.arm("123","fixture"),true);const at=s.armedAt;
    s.shellFocused=false;s.activeKey="123";s.check();s.check();
    assert.equal(s.worker.calls.length,1);assert.equal(s.worker.calls[0][4],"123");
    assert.equal(s.worker.calls[0][5],String(at));assert.equal(s.handoff,null);assert.equal(s.expected,"");
});

test("arming cannot resurrect a revoked gesture or accept a nested gesture",()=>{
    for(const field of ["target","expected","observedLoss","armedAt","pending","message"]){
        for(const reason of ["privacy","history","focus","clipboard","nested"]){
            const s=fixture();let value=s[field],once=false,nested;
            Object.defineProperty(s,field,{get:()=>value,set:v=>{
                value=v;if(once)return;once=true;
                if(reason==="privacy"){s.allowed=false;s.cancel("privacy");s.allowed=true;}
                if(reason==="history"){s.eligibleValues=[];if(s.historyChanged)s.historyChanged();else if(s.pending&&!s.eligible(s.expected))s.cancel("history");s.eligibleValues=["fixture"];}
                if(reason==="focus"){s.activeKey="456";s.check();s.activeKey="";s.check();}
                if(reason==="clipboard"){s.Quickshell.clipboardText="other";s.clipboardChanged("other");s.Quickshell.clipboardText="fixture";s.clipboardChanged("fixture");}
                if(reason==="nested")nested=s.arm("456","fixture");
            }});
            const armed=s.arm("123","fixture");
            assert.equal(armed,reason==="nested",field+" "+reason);
            if(reason==="nested")assert.equal(nested,false);
            else {assert.equal(s.pending,false);assert.equal(s.expected,"");assert.equal(s.target,"");assert.equal(s.armedAt,0);}
            assert.equal(s.arming,null);
            s.shellFocused=false;s.activeKey="123";s.check();
            assert.equal(s.worker.calls.length,reason==="nested"?1:0);
            if(reason==="nested")assert.equal(s.worker.calls[0]?.[4],"123");
        }
    }
});

test("cancel retires the previous gesture before another can reserve the slot",()=>{
    for(const field of ["pending","armedAt","target","expected","observedLoss","message"]){
        const s=fixture();assert.equal(s.arm("123","fixture"),true);
        let value=s[field],attempts=0;
        Object.defineProperty(s,field,{get:()=>value,set:v=>{
            value=v;
            if(++attempts===1)assert.equal(s.arm("456","fixture"),false,field);
        }});
        s.cancel("cancelled");
        assert.equal(s.pending,false);assert.equal(s.expected,"");assert.equal(s.target,"");
        assert.equal(s.armedAt,0);assert.equal(s.cancelling,false);
        assert.equal(s.arm("456","fixture"),true);
        s.shellFocused=false;s.activeKey="456";s.check();
        assert.equal(s.worker.calls.length,1);
        assert.equal(s.worker.calls[0][4],"456");
    }
});
