// SPDX-License-Identifier: MIT
const test=require("node:test"), assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/SwipeGesture.qml"),"utf8");
function fixture(){
    const timer=()=>({stop(){},restart(){}});
    const handler={active:true},point={device:{type:1},scenePosition:{x:100,y:80}};
    const callbacks={};
    const s={PointerDevice:{TouchScreen:1,TouchPad:2},pointer:handler,extraPoint:{active:false},
        pressed:true,tracking:false,rejected:false,claimed:false,finishing:false,terminalPreparing:false,
        terminalRevoked:false,startTransaction:null,sampleTransaction:null,acceptedIntent:false,displacement:0,speed:0,visualSpeed:0,
        inputDevice:"mouse",primaryPoint:null,origin:{x:0,y:0},lastPosition:0,lastMoveTime:0,
        velocityFresh:false,holdReadyDirection:0,lostGrabCheck:timer(),flickFreshness:timer(),holdConfirmation:timer(),
        direction:0,canPresent(){return true},canceled(){}};
    const names=["begin","clearFeedback","cancel","retireRejectedSession"];
    const code=names.map(name=>{
        const m=source.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"));
        assert.ok(m,name);return m[0];
    }).join("\n");
    Object.assign(s,new Function("scope","with(scope){"+code+";return {"+names.join(",")+"}}")(s));
    const policy=source.match(/^    onDirectionChanged: (.*)$/m)[1];
    const change=new Function("scope","with(scope){"+policy+"}");
    for(const k of ["inputDevice","primaryPoint","origin","lastMoveTime","tracking","direction"]){
        let v=s[k];
        Object.defineProperty(s,k,{get:()=>v,set:next=>{
            if(v===next)return;
            v=next;
            if(k==="direction")change(s);
            if(callbacks[k])callbacks[k]();
        }});
    }
    return {s,callbacks,handler,point,begin(){s.begin(handler,point)},lift(){s.pressed=false;s.retireRejectedSession()}};
}
for(const property of ["inputDevice","primaryPoint","origin","lastMoveTime","tracking"]){
    for(const boundary of ["policy","cancel"]){
        test(property+" "+boundary+" cannot admit a retired contact",()=>{
            const f=fixture(),s=f.s;
            f.callbacks[property]=()=>{delete f.callbacks[property];
                if(boundary==="cancel")s.cancel();
                else {s.direction=-1;s.direction=0;}
            };
            f.begin();
            assert.equal(s.rejected,true);
            assert.equal(s.claimed,false);
            assert.equal(s.acceptedIntent,false);
            assert.equal(s.startTransaction,null);
            f.lift();
            assert.equal(s.tracking,false);
            assert.equal(s.primaryPoint,null);
            assert.equal(s.rejected,false);
            s.pressed=true;
            f.begin();
            assert.equal(s.tracking,true);
            assert.equal(s.rejected,false);
            assert.equal(s.primaryPoint,f.handler);
        });
    }
}
test("nested begin during initial publication rejects the entire contact",()=>{
    const f=fixture();
    f.callbacks.inputDevice=()=>{delete f.callbacks.inputDevice;f.begin()};
    f.begin();
    assert.equal(f.s.rejected,true);
    f.lift();
    assert.equal(f.s.tracking,false);
    f.s.pressed=true;f.begin();
    assert.equal(f.s.tracking,true);
});
