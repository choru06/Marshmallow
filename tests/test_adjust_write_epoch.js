// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/AdjustRow.qml"),"utf8");
function fixture(pointer=false){
    const writes=[];
    const callbacks={value:null,releasePending:null};
    const scope={Qt:{Key_Right:1,Key_Left:2},pressed:false,pointerArmed:false,releasePending:pointer,pointerInvalidated:false,
        pointerContract:pointer?"A":"",contactEpoch:1,releaseEpoch:pointer?1:-1,
        editEpoch:{},keyWriting:false,terminalWriting:false,value:pointer?1.75:1,
        row:{editContract:"A",value:1,syncingValue:false,presentationActive:true,
            keyTarget(){return scope.value+0.05},settled(value){writes.push([this.editContract,value])},
            reconcile(){scope.value=this.value}},
        terminalTimer:{stop(){},restart(){}},reconcileTimer:{restart(){}}};
    for(const property of Object.keys(callbacks)){
        let v=scope[property];
        Object.defineProperty(scope,property,{get:()=>v,set:next=>{
            if(v===next)return;
            v=next;
            if(callbacks[property])callbacks[property]();
        }});
    }
    const names=["ownsPointer","nativeHorizontalKey","handleKeyPress","cancelPointer","finishRelease","commit"];
    const code=names.map(name=>{
        const i=source.indexOf("            function "+name+"(");
        assert.ok(i>=0,name);
        return source.slice(i,source.indexOf("\n            }",i)+14);
    }).join("\n");
    Object.assign(scope,new Function("scope","with(scope){"+code+";return {"+names.join(",")+"}}")(scope));
    function replace(restore){
        scope.row.editContract="B";scope.cancelPointer();
        if(restore){scope.row.editContract="A";scope.cancelPointer();}
    }
    function key(){scope.handleKeyPress({key:1,modifiers:0,accepted:false})}
    return {scope,writes,callbacks,replace,key};
}
for(const restore of [false,true]){
    test("key publication cannot write to changed contract, restore="+restore,()=>{
        const f=fixture();
        f.callbacks.value=()=>{f.callbacks.value=null;f.replace(restore)};
        f.key();
        assert.deepEqual(f.writes,[]);
        assert.equal(f.scope.value,1);
        f.key();
        assert.deepEqual(f.writes,[[restore?"A":"B",1.05]]);
    });
    test("release publication cannot write to changed contract, restore="+restore,()=>{
        const f=fixture(true);
        f.callbacks.releasePending=()=>{f.callbacks.releasePending=null;f.replace(restore)};
        f.scope.finishRelease();
        assert.deepEqual(f.writes,[]);
        assert.equal(f.scope.value,1);
        f.key();
        assert.deepEqual(f.writes,[[restore?"A":"B",1.05]]);
    });
}
test("reentrant key during pointer terminal notification does not replace the pending value",()=>{
    const f=fixture(true);
    f.callbacks.releasePending=()=>{f.callbacks.releasePending=null;f.key()};
    f.scope.finishRelease();
    assert.deepEqual(f.writes,[["A",1.75]]);
});
test("reentrant key during key publication cannot create another write",()=>{
    const f=fixture();
    f.callbacks.value=()=>{f.callbacks.value=null;f.key()};
    f.key();
    assert.deepEqual(f.writes,[["A",1.05]]);
});
