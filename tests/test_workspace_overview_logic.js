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

test("relocation preserves active and origin separately and rejects same workspace",()=>{
    const r=sample(); r.canRelocate=true;
    assert.equal(logic.relocationCommand(r,"window",r.windows[0].id,2).join("|"),"marshmallow-compositor|--group-control|relocate|window|1|3|2|1111111111111111|0123456789abcdef");
    assert.equal(logic.relocationCommand(r,"group",r.windows[1].id,1).join("|"),"marshmallow-compositor|--group-control|relocate|group|1|3|1|2222222222222222|0123456789abcdef");
    assert.equal(logic.relocationCommand(r,"group",r.windows[0].id,3),null);
    assert.equal(logic.relocationCommand(r,"group",r.windows[0].id,10),null);
    assert.equal(logic.relocationCommand(r,"window","bad",2),null);
    assert.equal(logic.relocationCommand({...r,canRelocate:false},"window",r.windows[0].id,2),null);
    assert.equal(logic.relocationCommand(sample(),"window",r.windows[0].id,2),null);
    assert.equal(logic.destinations(r).join(","),"1,2,4,5,6,7,8,9");
    r.windows.forEach(w=>{w.groupVisible=false;w.hidden=true;});
    r.workspaces[2].hidden=2;
    assert.equal(logic.movable(r,"group",r.windows[1].id),true);
    assert.equal(logic.matchesRelocation({ok:true,operation:"group",workspace:1,destination:2},"group",1,2),true);
    assert.equal(logic.matchesRelocation({ok:true,operation:"group",workspace:2,destination:2},"group",1,2),false);
});

test("drag edge scrolling is bounded and stops outside the viewport",()=>{
    assert.equal(logic.dragScrollDelta(-1,200),0);
    assert.equal(logic.dragScrollDelta(200,200),0);
    assert.equal(logic.dragScrollDelta(100,200),0);
    assert.equal(logic.dragScrollDelta(0,200),-16);
    assert.equal(logic.dragScrollDelta(199,200),16);
    assert.equal(logic.dragScrollDelta(28,200),-8);
    assert.equal(logic.dragScrollDelta(172,200),8);
    assert.equal(logic.dragScrollDelta(15,30),0);
    assert.equal(logic.dragScrollDelta(1,0),0);
    assert.equal(logic.dragScrollDelta(NaN,200),0);
});

test("inventory belongs to the requested workspace and clamped page",()=>{
    for(let total=0;total<=64;total++) for(let page=0;page<=12;page++) for(const requested of [0,3]) {
        const active=requested===0?3:1;
        const expected=Math.min(page,Math.max(0,Math.ceil(total/8)-1));
        const r=sample();
        r.active=active; r.total=total; r.page=expected;
        r.workspaces[2]={number:3,windows:total,hidden:0,groups:0};
        r.windows=Array.from({length:Math.min(8,total-expected*8)},(_,i)=>({
            id:(i+1).toString(16).padStart(16,"0"),title:"Window",app:"app",hidden:false,group:"",groupVisible:false,bounds:null}));
        assert.equal(logic.matchesInventory(r,requested,page),true);
        if (Math.ceil(total/8)>1) {
            const other=(expected+1)%Math.ceil(total/8);
            const stale={...r,page:other,windows:r.windows.slice(0,Math.min(8,total-other*8))};
            if (stale.windows.length===Math.min(8,total-other*8)) {
                assert.equal(logic.validReply(stale),true);
                assert.equal(logic.matchesInventory(stale,requested,page),false);
            }
        }
        assert.equal(logic.matchesInventory(r,2,page),false);
        assert.equal(logic.matchesInventory({...r,active:2},0,page),false);
    }
});

test("workspace inventory rejects contradictory summary and group observations",()=>{
    for(const mutate of [
        r=>r.workspaces[2].hidden=0,r=>r.workspaces[2].hidden=2,r=>r.workspaces[2].groups=0,
        r=>r.windows[1].groupVisible=false,r=>r.windows[0].groupVisible=false,
        r=>r.windows[1].group="4444444444444444",
        r=>{r.windows[1].group="";r.windows[1].groupVisible=false;},
        r=>{r.windows[0].hidden=true;r.workspaces[2].hidden=2;}
    ]) {
        const r=sample();r.canRelocate=true;mutate(r);
        assert.equal(logic.validReply(r),false);
        assert.equal(logic.command(r,"window",r.windows[0].id),null);
        assert.equal(logic.relocationCommand(r,"group",r.windows[0].id,2),null);
    }
});

test("workspace inventory permits unobserved members on another page",()=>{
    const r=sample();r.total=10;
    r.workspaces[2]={number:3,windows:10,hidden:2,groups:1};
    r.windows=Array.from({length:8},(_,i)=>({
        id:(i+1).toString(16).padStart(16,"0"),title:"Window",app:"app",hidden:i===0,
        group:i===0?"3333333333333333":"",groupVisible:i===0,bounds:null}));
    assert.equal(logic.validReply(r),true);
    assert.equal(logic.validReply({...r,workspaces:r.workspaces.map(w=>w.number===3?{...w,hidden:0}:w)}),false);
    assert.equal(logic.validReply({...r,workspaces:r.workspaces.map(w=>w.number===3?{...w,hidden:4}:w)}),false);
});
