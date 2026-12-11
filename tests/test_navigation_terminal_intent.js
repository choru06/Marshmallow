// SPDX-License-Identifier: MIT
const test=require("node:test"), assert=require("node:assert/strict"), fs=require("node:fs"), path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/NavigationIntentButton.qml"),"utf8");
const Intent=new Function(fs.readFileSync(path.join(__dirname,"../companion-shell/SettingIntent.js"),"utf8").replace(/^\.pragma library\s*$/m,"")+"\nreturn {accepts};")();
function fixture(){
    const calls=[];
    const scope={Intent,actionIntent:"A",armed:false,invalidated:false,heldIntent:"",intentRevision:0,
        finishing:false,enabled:true,visible:true,intentAccepted(){calls.push(scope.actionIntent)}};
    const notify={};
    const funcs=source.match(/^    function .*?\n    }/gms)||[];
    // Use the production handlers, not an independent state machine.
    const extract=name=>{
        const m=source.match(new RegExp("^    on"+name+": (.*)$","m"));
        if(!m)return "";
        if(m[1]!=="{")return m[1];
        return source.slice(m.index+m[0].length-1,source.indexOf("\n    }",m.index)+6);
    };
    const handlers=["Pressed","Clicked","Canceled","ActionIntentChanged","EnabledChanged","VisibleChanged"];
    const api=new Function("scope","with(scope){"+funcs.join("\n")+"\nreturn {"+handlers.map(h=>h+":function(){"+extract(h)+"}").join(",")+"}}")(scope);
    for(const key of ["actionIntent","armed","heldIntent","invalidated","enabled","visible","finishing"]){
        let value=scope[key];
        Object.defineProperty(scope,key,{get:()=>value,set:next=>{
            if(value===next)return;
            value=next;
            const handler=api[key[0].toUpperCase()+key.slice(1)+"Changed"];
            if(handler)handler();
            if(notify[key])notify[key](next);
        }});
    }
    return {scope,api,calls,notify};
}
for(const restore of [false,true])for(const property of ["armed","heldIntent"]){
    test("terminal reset "+property+" cannot redirect activation, restore="+restore,()=>{
        const f=fixture(),s=f.scope;
        f.api.Pressed();
        f.notify[property]=()=>{delete f.notify[property];s.actionIntent="B";if(restore)s.actionIntent="A"};
        f.api.Clicked();
        assert.deepEqual(f.calls,[]);
        f.api.Pressed();f.api.Clicked();
        assert.deepEqual(f.calls,[restore?"A":"B"]);
    });
}
test("reentrant clicked during reset is ignored",()=>{
    const f=fixture();f.api.Pressed();
    f.notify.armed=()=>{delete f.notify.armed;f.api.Clicked()};
    f.api.Clicked();assert.deepEqual(f.calls,["A"]);
});
test("disable and restore during terminal reset retires the press",()=>{
    const f=fixture();f.api.Pressed();
    f.notify.armed=()=>{delete f.notify.armed;f.scope.enabled=false;f.scope.enabled=true};
    f.api.Clicked();assert.deepEqual(f.calls,[]);
});
test("held action replacement, cancellation, direct activation and fresh contact",()=>{
    const f=fixture(),s=f.scope;
    f.api.Pressed();s.actionIntent="B";s.actionIntent="A";f.api.Clicked();
    assert.deepEqual(f.calls,[]);
    f.api.Pressed();f.api.Canceled();
    f.api.Clicked();assert.deepEqual(f.calls,["A"]);
    f.api.Pressed();f.api.Clicked();assert.deepEqual(f.calls,["A","A"]);
});
