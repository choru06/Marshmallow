// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const {test}=require("node:test");
const logic=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/GroupProfileLogic.js"),"utf8").replace(/^\.pragma library\s*/m,""),logic);
const sample=()=>({ok:true,enabled:true,profiles:[
    {name:"",status:"missing",workspace:0,members:[],save:["Super+Alt+Shift+s"],launch:[],restore:["Super+Alt+Shift+r"]},
    {name:"creative",status:"saved",workspace:3,members:[
        {appId:"org.blender.Blender",bounds:[0,0,7000,10000],allowed:true},
        {appId:"org.kde.krita",bounds:[7000,0,10000,10000],allowed:false}
    ],save:["Super+Ctrl+F1"],launch:["Super+Ctrl+F2"],restore:["Super+Ctrl+F3"]}
]});
test("valid inventory and stable selection",()=>{
    const data=sample();
    assert.equal(logic.validReply(data),true);
    assert.equal(logic.validReply({ok:true,enabled:false,profiles:[]}),true);
    assert.equal(logic.selectIndex(data.profiles,"creative"),1);
    assert.equal(logic.exactIndex(data.profiles,"creative"),1);
    assert.equal(logic.exactIndex(data.profiles,"gone"),-1);
    assert.equal(logic.exactIndex(data.profiles,""),0);
    assert.equal(logic.selectIndex(data.profiles,"gone"),0);
    assert.equal(logic.selectIndex([],"creative"),-1);
});
test("malformed, stale and duplicate rows fail closed",()=>{
    for(const change of [
        d=>d.profiles.push(d.profiles[1]),
        d=>d.profiles[0]=null,
        d=>d.profiles[1].workspace=10,
        d=>d.profiles[1].members[0].bounds=[0,0,0,10000],
        d=>d.profiles[1].members[0].appId=d.profiles[1].members[1].appId,
        d=>d.profiles[1].launch=[null],
        d=>d.profiles[0].members=d.profiles[1].members,
        d=>d.profiles[1].name="../dev",
        d=>d.enabled=false,
    ]) {
        const data=sample();change(data);assert.equal(logic.validReply(data),false);
    }
});
test("client supplied bidi and control characters cannot spoof labels",()=>{
    assert.equal(logic.displayId("one\u202etwo\u000a"),"one\ufffdtwo\ufffd");
    assert.equal(logic.displayId("한글-app"),"한글-app");
});

test("control checks live workspace, revision, target and operation",()=>{
    const profile=sample().profiles[1];
    profile.revision="0123456789abcdef";
    const live={ok:true,profile:"creative",workspace:3,target:"fedcba9876543210",summary:"one / two",count:2,revision:profile.revision,canLaunch:true,epoch:"1122334455667788"};
    assert.equal(logic.validControl(live,"creative"),true);
    for(const operation of ["save","launch","restore"]) assert.equal(logic.canControl(profile,live,operation),true);
    assert.equal(logic.canControl(profile,{...live,workspace:2},"restore"),false);
    assert.equal(logic.canControl(profile,{...live,epoch:"bad"},"restore"),false);
    assert.equal(logic.canControl(profile,{...live,revision:"missing"},"save"),false);
    assert.equal(logic.canControl(profile,{...live,target:"",summary:"",count:0},"save"),false);
    assert.equal(logic.canControl(profile,{...live,canLaunch:false},"launch"),false);
    assert.equal(logic.canControl(profile,live,"spawn"),false);
    assert.equal(logic.validOutcome({ok:true,operation:"launch",count:0},"launch"),true);
    assert.equal(logic.validOutcome({ok:true,operation:"save",count:0},"save"),false);
    assert.equal(logic.validOutcome({ok:true,operation:"save",count:2},"restore"),false);
});

test("auto restore progress binds profile and job, never treats waiting as completion",()=>{
    const profile=sample().profiles[1];
    profile.revision="0123456789abcdef";
    const live={ok:true,profile:"creative",workspace:3,target:"",summary:"",count:0,revision:profile.revision,canLaunch:true,epoch:"1122334455667788"};
    assert.equal(logic.canControl(profile,live,"auto-start"),true);
    assert.equal(logic.canControl(profile,{...live,canLaunch:false},"auto-start"),false);
    const ctx={profile:"creative",job:"",total:2};
    const waiting={ok:true,profile:"creative",job:"0000000000000001",total:2,ready:1,launched:2,status:"waiting"};
    assert.equal(logic.autoReply(waiting,ctx,"auto-start"),true);
    const active={...ctx,job:waiting.job,launched:2};
    assert.equal(logic.autoReply(waiting,active,"auto-poll"),true);
    assert.equal(logic.autoReply({...waiting,job:"0000000000000002"},active,"auto-poll"),false);
    assert.equal(logic.autoReply({...waiting,launched:1},active,"auto-poll"),false);
    assert.equal(logic.autoReply({...waiting,status:"restored"},active,"auto-poll"),false);
    assert.equal(logic.autoReply({...waiting,status:"restored",ready:2},active,"auto-poll"),true);
    assert.equal(logic.autoReply({...waiting,status:"cancelled",ready:0},active,"auto-cancel"),true);
    assert.equal(logic.autoReply({...waiting,profile:"dev"},active,"auto-poll"),false);
    assert.equal(logic.autoReply({...waiting,status:"restored",ready:2},ctx,"auto-start"),false);
});
