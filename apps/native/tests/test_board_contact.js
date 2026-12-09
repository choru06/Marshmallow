// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../qml/ReferenceCard.qml"),"utf8");
function load(name, state) {
    const m=source.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"));
    assert.ok(m,name);
    return new Function("state","with(state){return ("+m[0]+");}")(state);
}
function fixture() {
    const plane={}, row={id:"a",revision:1,x:100,y:200,size:240,source:"file:///a.jpg",groupName:"character"};
    const s={row,zoom:.75,canvas:plane,presentationActive:true,dragIntent:null,contactGeneration:0,offsetX:0,offsetY:0,
        events:[],dragChanged(v){s.events.push(v?"begin":"end")},moved(x,y){s.events.push([x,y])}};
    for(const name of ["contactSnapshot","sameContact","contactOffset","contactOptics","ownsContact",
        "beginContact","updateContact","cancelContact","finishContact","retireContact"])s[name]=load(name,s);
    return s;
}
test("fixed observed canvas and revision produce one bounded move",()=>{
    const s=fixture();
    const intent=s.contactSnapshot(s.row,s.zoom,s.canvas,120,200);
    assert.ok(s.beginContact(intent));
    assert.ok(s.updateContact(168,232));
    assert.equal(s.offsetX,48);assert.equal(s.offsetY,32);
    assert.ok(s.finishContact(168,232));
    assert.deepEqual(s.events,["begin","end",[164,243]]);
    assert.equal(s.dragIntent,null);assert.equal(s.offsetX,0);assert.equal(s.offsetY,0);
    assert.equal(s.finishContact(168,232),false);
    assert.equal(s.events.length,3);
});
test("a changed revision, coordinate plane, zoom or preview retires the contact",()=>{
    for(const mutate of [s=>s.row={...s.row,revision:2},s=>s.row={...s.row,source:"file:///b.jpg"},
        s=>s.row={...s.row,x:101},s=>s.zoom=1,s=>s.canvas={},s=>s.presentationActive=false]){
        const s=fixture(),intent=s.contactSnapshot(s.row,s.zoom,s.canvas,120,200);
        assert.ok(s.beginContact(intent));mutate(s);
        assert.equal(s.finishContact(168,232),false);
        assert.deepEqual(s.events,["begin","end"]);
        assert.equal(s.offsetX,0);assert.equal(s.offsetY,0);
    }
    const s=fixture(),intent=s.contactSnapshot(s.row,s.zoom,s.canvas,120,200);
    s.dragChanged=v=>{s.events.push(v?"begin":"end");if(!v)s.row={...s.row,revision:2};};
    assert.ok(s.beginContact(intent));
    assert.equal(s.finishContact(168,232),false);
    assert.deepEqual(s.events,["begin","end"]);
});
test("contact optics stay inside image mount and respect finish policy",()=>{
    const s=fixture();
    for(const w of [0,12,48,64,240,1440,NaN,Infinity])
    for(const h of [0,12,48,64,240,1440,NaN,Infinity])
    for(const at of [-1,0,.5,1,2,NaN])
    for(const distance of [0,1,12,100,10000,NaN])
    for(const enabled of [false,true]){
        const p=s.contactOptics(w,h,at,distance,.6,.45,enabled);
        assert.equal(p.visible,enabled&&Number.isFinite(w)&&w>=48&&Number.isFinite(h)&&h>=48);
        if(p.visible){
            assert.ok(p.x>=12&&p.x+p.width<=w-12+1e-9);
            assert.ok(p.light>0&&p.light<=.54&&p.shade>0&&p.shade<=.34);
        }
    }
    assert.equal(s.contactOptics(240,240,.5,10,0,0,true).visible,false);
    assert.ok(s.contactOptics(240,240,.5,100,.6,.45,true).width>s.contactOptics(240,240,.5,0,.6,.45,true).width);
});

test("transient presentation changes during release cannot restore authorization",()=>{
    const s=fixture(),intent=s.contactSnapshot(s.row,s.zoom,s.canvas,120,200);
    s.dragChanged=v=>{
        s.events.push(v?"begin":"end");
        if(!v){s.presentationActive=false;s.retireContact();s.presentationActive=true;}
    };
    assert.ok(s.beginContact(intent));
    assert.equal(s.finishContact(168,232),false);
    assert.deepEqual(s.events,["begin","end"]);
    assert.equal(s.beginContact(intent),false);
    assert.ok(s.beginContact(s.contactSnapshot(s.row,s.zoom,s.canvas,120,200)));
    assert.equal(s.beginContact(s.dragIntent),false);
});
