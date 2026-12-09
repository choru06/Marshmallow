// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../apps/native/qml/Notes.qml"),"utf8");
const ctx=vm.createContext({});
vm.runInContext(qml.match(/    function bodyRevealY\([^]*?\n    }/)[0],ctx);
test("reading reveal is bounded and preserves already visible matches",()=>{
    for(const origin of [-30,0,80])for(const viewport of [0,1,40,100,300])
    for(const extent of [0,80,200,600])for(const current of [origin-50,origin,origin+80,origin+400,NaN])
    for(const top of [origin,origin+10,origin+50,origin+250,NaN])for(const span of [0,12,80,200]){
        const bottom=top+span, margin=12;
        const next=ctx.bodyRevealY(current,origin,extent,viewport,top,bottom,margin);
        const high=origin+Math.max(0,extent-viewport);
        assert.ok(Number.isFinite(next)&&next>=origin&&next<=high);
        if(viewport>0&&Number.isFinite(top)&&top>=origin&&bottom<=origin+extent&&span<=viewport-2*Math.min(12,viewport/4)){
            assert.ok(next<=top+1e-9&&next+viewport>=bottom-1e-9);
            if(current>=origin&&current<=high&&top>=current+Math.min(12,viewport/4)
                &&bottom<=current+viewport-Math.min(12,viewport/4))assert.equal(next,current);
        }
    }
});
test("oversized match reveals its leading line rather than oscillating",()=>{
    assert.equal(ctx.bodyRevealY(200,0,1000,100,400,620,12),388);
    assert.equal(ctx.bodyRevealY(388,0,1000,100,400,620,12),388);
    assert.equal(ctx.bodyRevealY(200,0,1000,100,220,250,12),200);
});

function fixture() {
    const detail = {};
    const callbacks = [];
    const view = {height:100,originY:0,contentY:0,contentHeight:800,
        contentItem:{},dragging:false,cancels:0,cancelFlick(){this.cancels++}};
    const search = {text:"mark",parent:detail};
    const s = {bodyRevealGeneration:0,selected:true,bodySearchOpen:true,previewOpen:false,
        noteId:"a",revision:1,bodySearchField:search,root:{activeFocusItem:search},
        editorViewport:{visible:true,parent:detail,contentItem:view},
        editor:{text:"source",selectionStart:20,selectionEnd:24,
            positionToRectangle(n){return {x:0,y:200+n*2,height:16}},
            mapToItem(item,x,y){return {x,y}}},
        Qt:{callLater(fn){callbacks.push(fn)}}};
    const context=vm.createContext(s);
    for(const name of ["bodyRevealY","queueBodyReveal"]){
        const m=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],context);
    }
    return {s,view,flush(){for(const fn of callbacks.splice(0))fn()}};
}
test("deferred reveal observes the newest search without replacing focus",()=>{
    const {s,view,flush}=fixture();
    const original=s.root.activeFocusItem;
    s.queueBodyReveal(20,24);
    s.editor.selectionStart=30;s.editor.selectionEnd=34;s.queueBodyReveal(30,34);
    flush();
    assert.equal(view.cancels,1);
    assert.equal(view.contentY,196);
    assert.equal(s.root.activeFocusItem,original);
});
test("stale document, focus, presentation or dragging rejects delayed scroll",()=>{
    for(const mutate of [
        s=>s.bodyRevealGeneration++,
        s=>s.noteId="b",s=>s.revision++,
        s=>s.editor.text="other",s=>s.bodySearchField.text="other",
        s=>s.editor.selectionEnd=25,s=>s.selected=false,
        s=>s.bodySearchOpen=false,s=>s.previewOpen=true,
        s=>s.editorViewport.visible=false,
        s=>s.root.activeFocusItem={},
        s=>s.editorViewport.contentItem.dragging=true
    ]){
        const {s,view,flush}=fixture();s.queueBodyReveal(20,24);mutate(s);flush();
        assert.equal(view.cancels,0);assert.equal(view.contentY,0);
    }
});
