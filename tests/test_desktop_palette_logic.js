// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const {test}=require("node:test");
const logic=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/DesktopPaletteLogic.js"),"utf8").replace(/^\.pragma library\s*/m,""),logic);
const sample=()=>[{name:"creative",status:"saved",workspace:3,members:[{appId:"org.blender.Blender"},{appId:"org.kde.krita"}]},
    {name:"",status:"missing",workspace:0,members:[]}];
const live=()=>({query:"blender",windows:[{id:"1111111111111111",title:"Blender",app:"blender",workspace:3,hidden:false,group:"",groupSize:0}]});
test("rank exact, prefix, Korean initials, AND and delimiters",()=>{
    assert.equal(logic.rank("색상",["색상"])>logic.rank("색상",["색상 도구"]),true);
    assert.equal(logic.rank("ㅈㅇㅎㄱ",["작업환경"])>0,true);
    assert.equal(logic.rank("orgkde",["org.kde.krita"])>0,true);
    assert.equal(logic.rank("blender krita",["org.blender.Blender","org.kde.krita"])>0,true);
    assert.equal(logic.rank("blender missing",["org.blender.Blender"]),-1);
    assert.equal(logic.validQuery("x".repeat(129)),false);
    assert.equal(logic.validQuery("a\nb"),false);
    assert.equal(logic.validQuery("a b c d e f g h i"),false);
    assert.equal(logic.validQuery(""),true);
});
test("local routes keep shell available without live sources",()=>{
    assert.equal(logic.localRows("색상","all",[])[0].tab,"color");
    assert.equal(logic.localRows("세계 시간","tool",[])[0].tab,"world");
    assert.equal(logic.localRows("workspace 3","workspace",[])[0].workspace,3);
    assert.equal(logic.localRows("blender krita","profile",sample())[0].name,"creative");
    assert.equal(logic.localRows("기본 슬롯","profile",sample())[0].name,"");
    assert.equal(logic.localRows("","workspace",[]).length,9);
    assert.equal(logic.localRows("","tool",[]).length,12);
    assert.equal(logic.localRows("","window",sample()).length,0);
    assert.equal(logic.localRows("","bad",sample()).length,0);
});
test("combined results and key identity withstand late profile arrival",()=>{
    const rows=logic.combinedRows("blender","all",sample(),live());
    assert.equal(rows[0].kind,"window");
    assert.equal(rows[1].kind,"profile");
    assert.equal(logic.selection(rows,"profile:creative"),"profile:creative");
    assert.equal(logic.moveSelection(rows,"window:1111111111111111",1),"profile:creative");
    assert.equal(logic.moveSelection(rows,"profile:creative",1),"profile:creative");
    assert.equal(logic.selection([],"profile:creative"),"");
    assert.equal(logic.combinedRows("blender","profile",sample(),live()).length,1);
    assert.equal(logic.combinedRows("krita","all",sample(),live()).some(r=>r.kind==="window"),false);
    assert.equal(logic.combinedRows("x".repeat(129),"all",sample(),live()).length,0);
    assert.equal(logic.safeLabel("a\u202eb"),"a\ufffdb");
});
test("only allowlisted routes with bounded targets are emitted",()=>{
    assert.equal(logic.route({kind:"tool",tab:"window-search"},"blender").query,"");
    assert.equal(logic.route({kind:"tool",tab:"color"},"").tab,"color");
    assert.equal(logic.route({kind:"tool",tab:"exec"},""),null);
    assert.equal(logic.route({kind:"workspace",workspace:10},""),null);
    assert.equal(logic.route({kind:"workspace",workspace:3},"").workspace,3);
    assert.equal(logic.route({kind:"profile",name:"../escape"},""),null);
    assert.equal(logic.route({kind:"profile",name:""},"").name,"");
    assert.equal(logic.route({kind:"window",index:0},""),null);
});
