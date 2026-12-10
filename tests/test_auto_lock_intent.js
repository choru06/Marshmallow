// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/AutoLockState.qml"),"utf8");
function fixture() {
    const requests=[];
    const timer={running:false,stop(){this.running=false},restart(){this.running=true}};
    const s={started:true,watching:true,grace:timer,gracePassed:true,idle:true,attempted:false,
        minutes:5,epoch:1,message:"",dispatchGate:{intent:null,inFlight:null,serial:0,nonce:'fixture'},qsTr:x=>x,
        Quickshell:{shellPath:x=>x},executable:"/fixture/marshmallow-daemon",locking:{running:false,epoch:0,token:"",start(args){requests.push(args);this.running=true;return true}}};
    const names=["retireLockIntent","resetInterval","observationCurrent","lockIntentCurrent","authorizeLock","finishLock","considerLock","idleObserved"]
        .filter(name=>source.includes("    function "+name+"("));
    const funcs=names.map(name=>{
        const i=source.indexOf("    function "+name+"(");
        return source.slice(i,source.indexOf("\n    }",i)+6);
    }).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"};}")(s));
    return {s,requests,finish(result={ok:true,value:{requested:true,alreadyLocked:false}}){
        s.locking.running=false;
        if(s.finishLock)s.finishLock(result,s.locking.epoch,s.locking.token);
    }};
}
test("idle revocation and reentry during publication cannot dispatch",()=>{
    for(const boundary of ["attempted","epoch","message"]){
        const {s,requests}=fixture();
        const owner=boundary==="epoch"?s.locking:s;
        let value=owner[boundary],nested;
        Object.defineProperty(owner,boundary,{get:()=>value,set:v=>{
            value=v;
            if(boundary==="attempted"&&!v || boundary==="message"&&v!=="화면 잠금 요청 중…")return;
            nested=s.considerLock();
            s.idle=false;s.idleObserved();
            s.idle=true;s.idleObserved();
        }});
        assert.equal(s.considerLock(),false,boundary);
        assert.equal(nested,false,boundary);
        assert.equal(requests.length,0,boundary);
        assert.equal(s.dispatchGate.intent,null);
    }
});
test("settings and grace retirement cannot be undone by restoring the old values",()=>{
    for(const change of ["minutes","inhibited","epoch"]){
        const {s,requests}=fixture();
        let value="";
        Object.defineProperty(s,"message",{get:()=>value,set:v=>{
            value=v;if(v!=="화면 잠금 요청 중…")return;
            if(change==="epoch"){s.epoch++;s.retireLockIntent();s.epoch--;}
            else {
                const old=s.minutes;
                if(change==="minutes")s.minutes=10;else s.watching=false;
                s.resetInterval();
                s.minutes=old;s.watching=true;s.gracePassed=true;s.attempted=true;
            }
        }});
        assert.equal(s.considerLock(),false);
        assert.equal(requests.length,0);
    }
});
test("one live idle observation dispatches once, and the next actual idle may dispatch",()=>{
    const {s,requests,finish}=fixture();
    assert.equal(s.considerLock(),true);
    assert.equal(s.considerLock(),false);
    assert.deepEqual(requests,[[s.executable,"--auto-lock","lock",requests[0][3],"shell.qml"]]);
    assert.equal(requests.length,1);
    finish();
    s.idle=false;s.idleObserved();s.idle=true;s.idleObserved();
    assert.equal(requests.length,2);
});

test("a dispatched helper cannot lock after activity resumes or policy changes, even if values recover",()=>{
    for(const boundary of ["activity","duration","inhibitor","epoch"]){
        const {s,requests,finish}=fixture();
        assert.equal(s.considerLock(),true);
        const token=requests[0][3];
        assert.equal(typeof token,"string");
        if(boundary==="activity"){
            s.idle=false;s.idleObserved();s.idle=true;s.idleObserved();
        } else if(boundary==="epoch"){
            s.epoch++;s.retireLockIntent();s.epoch--;
        } else {
            const minutes=s.minutes;
            if(boundary==="duration")s.minutes=10;else s.watching=false;
            s.resetInterval();
            s.minutes=minutes;s.watching=true;s.gracePassed=true;s.attempted=true;
        }
        assert.equal(s.authorizeLock(token),"retired",boundary);
        finish({ok:false,error:"auto-lock-retired"});
        assert.equal(s.dispatchGate.inFlight,null);
    }
});
test("only the current idle request can be authorized exactly once",()=>{
    const {s,requests,finish}=fixture();
    assert.equal(s.considerLock(),true);
    const old=requests[0][3];
    assert.equal(s.authorizeLock("different"),"retired");
    assert.equal(s.authorizeLock(old),"authorized");
    assert.equal(s.authorizeLock(old),"retired");
    finish();
    s.idle=false;s.idleObserved();s.idle=true;s.idleObserved();
    assert.equal(requests.length,2);
    const current=requests[1][3];
    assert.notEqual(current,old);
    assert.equal(s.authorizeLock(old),"retired");
    assert.equal(s.authorizeLock(current),"authorized");
});
test("revocation while a dispatched helper is starting still retires its IPC authorization",()=>{
    const {s,requests}=fixture();
    const start=s.locking.start.bind(s.locking);
    s.locking.start=args=>{
        const result=start(args);
        s.idle=false;s.idleObserved();
        s.idle=true;s.idleObserved();
        return result;
    };
    assert.equal(s.considerLock(),true);
    assert.equal(requests.length,1);
    assert.equal(s.authorizeLock(requests[0][3]),"retired");
});
