// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const {test}=require("node:test");
const logic=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/WorkspaceOverviewLogic.js"),"utf8").replace(/^\.pragma library\s*/m,""),logic);
const sample=()=>({ok:true,epoch:"0123456789abcdef",active:1,selected:3,page:0,total:2,
    workspaces:Array.from({length:9},(_,i)=>({number:i+1,windows:i===2?2:0,hidden:i===2?1:0,groups:i===2?1:0})),
    windows:[{id:"1111111111111111",title:"A",app:"app.a",hidden:false,group:"3333333333333333",groupVisible:true,bounds:[0,0,5000,10000]},
        {id:"2222222222222222",title:"B",app:"app.b",hidden:true,group:"3333333333333333",groupVisible:true,bounds:[5000,0,10000,10000]}],
    profiles:["creative"]});
test("inventory bounds and navigation markers",()=>{
    const r=sample();
    assert.equal(logic.validReply(r),true);
    assert.equal(logic.command(r,"workspace","").join("|"),"marshmallow-compositor|--group-control|navigate|workspace|1|3||0123456789abcdef");
    assert.equal(logic.command(r,"group",r.windows[0].id).join("|"),"marshmallow-compositor|--group-control|navigate|group|1|3|1111111111111111|0123456789abcdef");
    assert.equal(logic.command(r,"window","unknown"),null);
    assert.equal(logic.command(r,"close",r.windows[0].id),null);
    assert.equal(logic.matchesOutcome({ok:true,operation:"window",workspace:3},"window",3),true);
    assert.equal(logic.matchesOutcome({ok:true,operation:"window",workspace:2},"window",3),false);
});
test("malformed inventory fails closed",()=>{
    for(const mutate of [
        r=>r.workspaces.pop(),r=>r.workspaces[2].hidden=3,r=>r.windows[1].id=r.windows[0].id,
        r=>r.windows[0].bounds=[0,0,10001,10000],r=>r.page=1,r=>r.profiles.push("creative"),
        r=>r.profiles=["../escape"],r=>r.windows[0].group="",r=>r.windows.pop(),r=>r.total=3
    ]) { const r=sample();mutate(r);assert.equal(logic.validReply(r),false); }
    const r=sample();r.windows[0].groupVisible=false;
    assert.equal(logic.command(r,"group",r.windows[0].id),null);
    assert.equal(logic.safeLabel("a\u202eb"),"a\ufffdb");
    assert.equal(logic.groupNumber(sample().windows,"3333333333333333"),1);
});
