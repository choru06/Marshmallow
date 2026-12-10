const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const board=fs.readFileSync(path.join(__dirname,"../qml/ReferenceBoard.qml"),"utf8");
const card=fs.readFileSync(path.join(__dirname,"../qml/ReferenceCard.qml"),"utf8");
const extract=(name,source)=>source.match(new RegExp("^    function "+name+"\\([^\\n]*\\) \\{[\\s\\S]*?^    \\}","m"))?.[0];
const functions=["focusRevealAxis","focusedCardCurrent","revealFocusedCard"].map(name=>extract(name,board)).filter(Boolean);
const handler=card.match(/^    onActiveFocusChanged: ([^\n]+)/m)?.[1]||"";
function fixture(row={id:"a",revision:1,x:3600,y:3800,size:240}) {
    const target={row,activeFocus:true,visible:true,enabled:true,contactActive:false,contactGeneration:0,pointerFocusPending:false};
    const viewport={width:600,height:400,contentWidth:3072,contentHeight:3072,contentX:0,contentY:0,cancelled:0,
        cancelFlick(){this.cancelled++}};
    const scope={viewport,zoom:.75,visibleCards:[row],dragging:false};
    for(const name of ["focusRevealAxis","focusedCardCurrent","revealFocusedCard"]){
        if(extract(name,board))scope[name]=new Function("s","with(s){"+functions.join("\n")+"\nreturn "+name+"}")(scope);
    }
    target.focusEntered=()=>scope.revealFocusedCard?.(target);
    target.focus=()=>new Function("s","with(s){"+handler+"}")(target);
    return {target,viewport,scope};
}
test("keyboard focus reveals a distant card without changing selection or scale",()=>{
    const {target,viewport,scope}=fixture();
    target.focus();
    assert.equal(viewport.cancelled,1);
    assert.equal(viewport.contentX,2280);
    assert.equal(viewport.contentY,2630);
    assert.equal(scope.zoom,.75);
    assert.equal(target.row.id,"a");
});
test("pointer focus, hidden cards and active drags cannot pan the board",()=>{
    const {target,viewport,scope}=fixture();
    target.pointerFocusPending=true; target.focus(); assert.equal(viewport.cancelled,0);
    target.pointerFocusPending=false;target.visible=false;target.focus();assert.equal(viewport.cancelled,0);
    target.visible=true;scope.dragging=true;target.focus();assert.equal(viewport.cancelled,0);
    scope.dragging=false;target.contactActive=true;target.focus();assert.equal(viewport.cancelled,0);
    assert.equal(viewport.contentX,0);assert.equal(viewport.contentY,0);
});
test("a visible card never pulls a settled viewport, but retires old inertia",()=>{
    const {target,viewport}=fixture({id:"a",revision:1,x:100,y:200,size:120});
    target.focus();
    assert.equal(viewport.cancelled,1);
    assert.equal(viewport.contentX,0);
    assert.equal(viewport.contentY,0);
});
test("retired focus or changed card during cancellation cannot publish stale pan",()=>{
    for(const mutate of [s=>s.target.activeFocus=false,s=>s.target.contactGeneration++,s=>s.scope.visibleCards=[]]){
        const s=fixture();
        s.viewport.cancelFlick=()=>{s.viewport.cancelled++;mutate(s)};
        s.target.focus();
        assert.equal(s.viewport.cancelled,1);
        assert.equal(s.viewport.contentX,0);
        assert.equal(s.viewport.contentY,0);
    }
});
test("axis reveal clamps all edges and maximizes visibility for oversized cards",()=>{
    const {scope}=fixture();
    assert.equal(typeof scope.focusRevealAxis,"function");
    const reveal=scope.focusRevealAxis;
    for(const view of [100,240,600])for(const size of [60,240,720])for(const start of [0,120,3000-size])
        for(const position of [0,100,1000,3000-view]){
            const next=reveal(position,3000,view,start,size);
            assert.ok(next>=0&&next<=3000-view);
            assert.ok(Math.min(next+view,start+size)-Math.max(next,start)>=Math.min(view,size)-1e-8);
            const oldVisible=Math.min(position+view,start+size)-Math.max(position,start);
            if(oldVisible>=Math.min(view,size))assert.equal(next,position);
        }
    assert.equal(reveal(0,3000,0,120,240),null);
    assert.equal(reveal(NaN,3000,100,120,240),null);
});
test("card has distinct noninteractive focus paint and pointer guard",()=>{
    assert.ok(card.includes('objectName: "referenceFocusRing"'));
    assert.ok(card.includes("visible: card.activeFocus && card.visible && card.enabled"));
    assert.ok(card.includes("card.pointerFocusPending = true"));
    assert.ok(card.includes("finally { card.pointerFocusPending = false; }"));
    assert.ok(board.includes("onFocusEntered: root.revealFocusedCard(cardDelegate)"));
});
