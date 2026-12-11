// SPDX-License-Identifier: MIT
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ToolResult.qml"),"utf8");
function fixture(){
    const a={value:"12.5 cm",detail:"length",label:"Copy",payload:"12.5"};
    const b={value:"99 cm",detail:"length",label:"Copy",payload:"99"};
    const writes=[],observers={};
    const s={copySnapshot:a,copyRevision:0,copyHeld:false,copyInvalidated:false,
        copyAdmission:null,copyDispatching:false,copyNeedsRetry:true,heldCopy:null,copyRequested(value){writes.push(value)}};
    const names=["sameCopy","beginCopy","cancelCopy","finishCopy"];
    const code=names.map(name=>source.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"))[0]).join("\n");
    Object.assign(s,new Function("scope","with(scope){"+code+";return {"+names.join(",")+"}}")(s));
    const change=new Function("scope","with(scope){"+source.match(/    onCopySnapshotChanged: \{([^]*?)\n    }/)[1]+"}");
    for(const k of ["copySnapshot","copyNeedsRetry","heldCopy","copyInvalidated","copyHeld"]){
        let v=s[k];
        Object.defineProperty(s,k,{get:()=>v,set:next=>{
            if(Object.is(v,next))return;
            v=next;
            if(k==="copySnapshot")change(s);
            if(observers[k])observers[k]();
        }});
    }
    return {s,a,b,writes,observers};
}
for(const property of ["copyNeedsRetry","heldCopy","copyHeld"]){
    for(const restore of [false,true])test(property+" cannot redirect the displayed press, restore="+restore,()=>{
        const f=fixture(),s=f.s;
        f.observers[property]=()=>{delete f.observers[property];s.copySnapshot=f.b;if(restore)s.copySnapshot=f.a};
        s.beginCopy();assert.equal(s.finishCopy(),false);
        assert.deepEqual(f.writes,[]);
        s.beginCopy();assert.equal(s.finishCopy(),true);
        assert.deepEqual(f.writes,[restore?"12.5":"99"]);
    });
}
test("nested finish from opening notification cannot dispatch early or twice",()=>{
    const f=fixture(),s=f.s;
    f.observers.heldCopy=()=>{delete f.observers.heldCopy;assert.equal(s.finishCopy(),false)};
    s.beginCopy();assert.equal(s.finishCopy(),true);
    assert.deepEqual(f.writes,["12.5"]);
});
test("cancel from opening notification cannot rearm the retired press",()=>{
    const f=fixture(),s=f.s;
    f.observers.heldCopy=()=>{delete f.observers.heldCopy;s.cancelCopy()};
    s.beginCopy();
    assert.equal(s.copyHeld,false);assert.equal(s.heldCopy,null);
    assert.equal(s.copyAdmission,null);
    s.beginCopy();assert.equal(s.finishCopy(),true);assert.deepEqual(f.writes,["12.5"]);
});
test("ordinary direct activation and new contact remain available",()=>{
    const f=fixture(),s=f.s;
    assert.equal(s.finishCopy(),true);
    s.beginCopy();assert.equal(s.finishCopy(),true);
    assert.deepEqual(f.writes,["12.5","12.5"]);
});
