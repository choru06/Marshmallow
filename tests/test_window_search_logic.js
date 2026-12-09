// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const {test}=require("node:test");
const logic=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/WindowSearchLogic.js"),"utf8").replace(/^\.pragma library\s*/m,""),logic);
const spec=()=>({query:"ㅂㄹㄷ",scope:0,filter:"all",page:0});
const sample=()=>({ok:true,epoch:"0123456789abcdef",active:1,query:"ㅂㄹㄷ",scope:0,filter:"all",page:0,total:2,
    windows:[{id:"1111111111111111",workspace:3,title:"블렌더",app:"org.blender.Blender",hidden:false,group:"3333333333333333",groupVisible:true,groupSize:2},
        {id:"2222222222222222",workspace:3,title:"Krita",app:"org.kde.krita",hidden:true,group:"3333333333333333",groupVisible:true,groupSize:2}]});
test("bounded query and CLI argv",()=>{
    assert.equal(logic.command(spec()).join("|"),"marshmallow-compositor|--group-control|search|ㅂㄹㄷ|0|all|0");
    for(const change of [s=>s.query="x".repeat(129),s=>s.query="a\nb",s=>s.query="a b c d e f g h i",s=>s.scope=10,s=>s.filter="bad",s=>s.page=-1]){
        const s=spec();change(s);assert.equal(logic.command(s),null);
    }
    assert.equal(logic.validSpec({...spec(),query:""}),true);
});
test("reply rejects stale requests and malformed rows",()=>{
    assert.equal(logic.validReply(sample(),spec()),true);
    for(const change of [r=>r.query="old",r=>r.scope=3,r=>r.filter="visible",r=>r.page=1,r=>r.total=3,
        r=>r.windows[0].workspace=0,r=>r.windows[1].id=r.windows[0].id,r=>r.windows[1].workspace=2,
        r=>r.windows[0].groupSize=1,r=>r.windows[1].groupVisible=false,r=>r.windows[0].title=null]){
        const r=sample();change(r);assert.equal(logic.validReply(r,spec()),false);
    }
    assert.equal(logic.validReply({...sample(),filter:"visible"},{...spec(),filter:"visible"}),false);
    assert.equal(logic.validReply({...sample(),scope:2},{...spec(),scope:2}),false);
    assert.equal(logic.validReply({...sample(),page:0,total:0,windows:[]},{...spec(),page:2}),true);
});
test("keyboard selection clamps and preserves existing identity",()=>{
    const rows=sample().windows;
    assert.equal(logic.nextIndex(rows,0,1),1);
    assert.equal(logic.nextIndex(rows,1,1),1);
    assert.equal(logic.nextIndex(rows,0,-1),0);
    assert.equal(logic.nextIndex([],0,1),-1);
    assert.equal(logic.selectedIndex(rows,rows[1].id),1);
    assert.equal(logic.selectedIndex(rows,"bad"),0);
    assert.equal(logic.safeLabel("a\u202eb"),"a\ufffdb");
});
test("navigation and relocation use each result's actual workspace",()=>{
    const r=sample(),s=spec();
    assert.equal(logic.actionCommand(r,s,0,"workspace",0).join("|"),"marshmallow-compositor|--group-control|navigate|workspace|1|3||0123456789abcdef");
    assert.equal(logic.actionCommand({...r,active:3},s,0,"workspace",0),null);
    assert.equal(logic.actionCommand(r,s,0,"window",0).join("|"),"marshmallow-compositor|--group-control|navigate|window|1|3|1111111111111111|0123456789abcdef");
    assert.equal(logic.actionCommand(r,s,1,"move-group",1).join("|"),"marshmallow-compositor|--group-control|relocate|group|1|3|1|2222222222222222|0123456789abcdef");
    assert.equal(logic.actionCommand(r,s,1,"move-window",3),null);
    assert.equal(logic.actionCommand(r,s,1,"move-window",0),null);
    assert.equal(logic.actionCommand(r,s,9,"window",0),null);
    assert.equal(logic.actionCommand(r,s,0,"close",0),null);
    r.windows.forEach(w=>{w.groupVisible=false;w.hidden=true;});
    assert.equal(logic.actionCommand(r,s,0,"group",0),null);
    assert.equal(!!logic.actionCommand(r,s,0,"move-group",2),true);
    assert.equal(logic.matchesAction({ok:true,operation:"group",workspace:1,destination:2},{operation:"group",workspace:1,destination:2}),true);
    assert.equal(logic.matchesAction({ok:true,operation:"group",workspace:2,destination:2},{operation:"group",workspace:1,destination:2}),false);
});

test("all navigation surfaces use the Rust Unicode scalar and whitespace contract",()=>{
    const nav=require("./qml_js_loader")("DesktopNavigatorLogic.js");
    const palette=require("./qml_js_loader")("DesktopPaletteLogic.js");
    const specs=q=>[logic.validSpec({...spec(),query:q}),nav.validSpec({query:q,kind:"all",page:0}),palette.validQuery(q)];
    for(const separator of [" ","\u00a0","\u1680",...Array.from({length:11},(_,i)=>String.fromCharCode(0x2000+i)),"\u2028","\u2029","\u202f","\u205f","\u3000"]) {
        assert.deepEqual(specs(Array(8).fill("a").join(separator)),[true,true,true]);
        assert.deepEqual(specs(Array(9).fill("a").join(separator)),[false,false,false]);
    }
    for(const q of ["\ud800","\udc00","a\ud800b","\na","a\u0085","😀".repeat(129),"a".repeat(129)])
        assert.deepEqual(specs(q),[false,false,false]);
    for(const q of ["😀".repeat(128),"a".repeat(128),Array(9).fill("a").join("\ufeff"),"\ufeff","a b"])
        assert.deepEqual(specs(q),[true,true,true]);
    assert.equal(logic.command({...spec(),query:" \ufeff "})[3]," \ufeff ");
    assert.equal(nav.command({query:" \ufeff ",kind:"all",page:0})[3]," \ufeff ");
    assert.equal(palette.rank("\ufeff",["색상"]),-1);
    assert.equal(nav.localRows({query:"\ufeff",kind:"tools",page:0},[]).length,0);
    assert.equal(palette.combinedRows(" blender ","window",[],{...sample(),query:" blender "}).length,2);
    assert.equal(palette.combinedRows(" blender ","window",[],{...sample(),query:"blender"}).length,0);
});

test("held window actions bind the displayed identity, command, stage and destination",()=>{
    const r=sample(),s=spec();
    const intent=(operation,destination,confirming=true,index=0,generation=7,reply=r)=>
        logic.actionIntent(reply,s,index,operation,destination,generation,confirming);
    const first=intent("move-window",2);
    assert.ok(first);
    assert.equal(intent("move-window",0),"");
    assert.ok(intent("move-window",0,false));
    for(const other of [intent("move-window",4),intent("move-group",2),
        intent("move-window",2,true,1),intent("move-window",2,true,0,8),
        intent("move-window",0,false),intent("window",0),
        intent("move-window",2,true,0,7,{...r,epoch:"1111111111111111"}),
        intent("move-window",2,true,0,7,{...r,windows:[{...r.windows[0],title:"New title"},r.windows[1]]})]){
        assert.ok(other);
        assert.notEqual(first,other);
        const held=logic.beginAction(first);
        assert.equal(logic.acceptsAction(held,other),false);
        const retired=logic.observeAction(held,other);
        assert.equal(logic.acceptsAction(logic.observeAction(retired,first),first),false);
    }
    const held=logic.beginAction(first);
    assert.equal(logic.observeAction(held,first),held);
    assert.equal(logic.acceptsAction(held,first),true);
    assert.equal(logic.acceptsAction(null,first),true);
    assert.equal(logic.acceptsAction(null,""),false);
    assert.equal(logic.acceptsAction(logic.beginAction(""),first),false);
    assert.equal(logic.acceptsAction(logic.observeAction(held,""),first),false);
    assert.equal(logic.actionIntent(r,s,0,"unknown",2,7,false),"");
});

test("search refuses inconsistent group cardinality and visibility before any action",()=>{
    for(const mutate of [
        r=>r.windows.forEach(w=>w.groupVisible=false),
        r=>r.windows[0].hidden=true,
        r=>{r.total=3;r.windows.push({...r.windows[0],id:"5555555555555555"});}
    ]) {
        const r=sample();mutate(r);
        assert.equal(logic.validReply(r,spec()),false);
        assert.equal(logic.actionCommand(r,spec(),0,"window",0),null);
        assert.equal(logic.actionCommand(r,spec(),0,"move-group",2),null);
    }
    const r=sample();r.total=1;r.windows=[r.windows[1]];
    assert.equal(logic.validReply(r,spec()),true);
    assert.ok(logic.actionCommand(r,spec(),0,"move-group",2));
});
