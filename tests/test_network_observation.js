// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const net=require("node:net");
const N=require("./qml_js_loader")("NetworkObservation.js");
test("IPv4 and IPv6 agree with Node's independent parser across generated cases",()=>{
    const cases=["","::","::1",":::","2001:::1","1:2:3:4:5:6:7:8:9","1:2:3:4:5:6:7:8::","::ffff:192.0.2.1","1:2:3:4:5:6:192.0.2.1","1:2:3:4:5:6:7:192.0.2.1","0.0.0.0","01.2.3.4","1.2.3.4\n","2001:db8::1\n","2001:db8:","2001:db8::","0:0:0:0:0:0:0:0"];
    for(let octet=0;octet<=300;octet++)cases.push(octet+".1.2.3","1.2.3."+octet,"::ffff:192.0.2."+octet);
    for(let n=0;n<=10;n++)for(let m=0;m<=10;m++){
        const left=Array(n).fill("ab12").join(":"),right=Array(m).fill("0").join(":");
        cases.push(left+"::"+right,left+":"+right);
    }
    for(const host of cases)for(const family of [0,4,6]){
        const expected=net.isIP(host);
        assert.equal(N.validIp(host,family,false),expected!==0&&(family===0||expected===family),host+" / "+family);
    }
});
test("scoped addresses only belong to IPv6 DNS and reject unsafe zone names",()=>{
    for(const zone of ["eth0","enp2s0","1","wg.1","eth-1"]){
        assert.equal(N.validIp("fe80::1%"+zone,0,true),true);
        assert.equal(N.validIp("fe80::1%"+zone,6,false),false);
        assert.equal(N.validIp("192.0.2.1%"+zone,0,true),false);
    }
    for(const zone of ["","a b","x/y","x%y","a".repeat(16),"x\n"])
        assert.equal(N.validIp("fe80::1%"+zone,0,true),false);
});

test("network copy matches the actual observation and never a replacement",()=>{
    const a={observation:{},payload:"192.0.2.1",allowed:true};
    assert.ok(N.sameCopy(a,{...a}));
    for(const change of [{observation:{}},{payload:"192.0.2.2"},{allowed:false}])
        assert.equal(N.sameCopy(a,{...a,...change}),false);
    assert.equal(N.sameCopy({...a,payload:""},{...a,payload:""}),false);
    assert.equal(N.sameCopy(null,a),false);
});
test("diagnostic shapes never turn unknown or partial observations into success",()=>{
    const cases={full:"check",limited:"attention",portal:"attention",none:"cross",unknown:"unknown",unavailable:"unknown",resolved:"unknown",unresolved:"unknown"};
    for(const [state,expected] of Object.entries(cases)) {
        assert.equal(N.connectivityMark(state,false),expected);
        assert.equal(N.connectivityMark(state,true),state==="resolved"?"check":state==="unresolved"?"cross":"unknown");
    }
    for(const value of [null,undefined,{},42,""]) assert.equal(N.connectivityMark(value,false),"unknown");
});
