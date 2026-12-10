// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/SurfaceShadow.qml"),"utf8");

// Exercise the actual production first-use functions. The previous eager
// sourceComponent binding is executed when the new functions are absent.
function fixture(src, initialMode="raster") {
    const created=[];
    const rasterComponent={name:"raster"},sceneGraphComponent={name:"graph"};
    const values={rasterComponent,sceneGraphComponent,requestedRenderer:null,
        shadow:{sceneGraphEnabled:initialMode==="graph"}};
    let selected=null,serial=0;
    const renderer={get sourceComponent(){return selected},
        set sourceComponent(value){
            if(value===selected)return;
            selected=value;
            if(value)created.push({name:value.name,serial:++serial});
        }};
    values.renderer=renderer;
    values.rendererTurn={running:false,starts:0,
        start(){this.running=true;++this.starts},stop(){this.running=false}};
    const methods=["queueRenderer","loadRenderer"].map(name=>
        src.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"))?.[0]);
    const lazy=methods.every(Boolean);
    if(lazy) {
        Object.assign(values,Function("s","with(s){"+methods.join("\n")+"\nreturn {queueRenderer,loadRenderer};}")(values));
    } else {
        const eager=src.match(/sourceComponent: (shadow\.sceneGraphEnabled[^\n]+)/);
        assert.ok(eager,"old eager renderer binding");
        values.queueRenderer=()=>{renderer.sourceComponent=Function("s","with(s){return "+eager[1]+"}")(values)};
        values.loadRenderer=values.queueRenderer;
        values.queueRenderer();
    }
    function request(mode,visible){
        values.shadow.sceneGraphEnabled=mode==="graph";
        values.requestedRenderer=visible?(mode==="graph"?sceneGraphComponent:rasterComponent):null;
        values.queueRenderer();
    }
    function deliver(){
        values.rendererTurn.running=false;
        values.loadRenderer();
    }
    return {values,created,request,deliver};
}
test("hidden first use allocates neither raster nor geometry",()=>{
    for(const mode of ["raster","graph"]){
        const f=fixture(source,mode);
        f.request(mode,false);f.deliver();
        assert.deepEqual(f.created,[]);
        assert.equal(f.values.renderer.sourceComponent,null);
    }
});
test("withdrawn first use never allocates after delivery",()=>{
    const f=fixture(source);
    f.request("raster",true);f.request("raster",true);
    assert.equal(f.values.rendererTurn.starts,1);
    assert.deepEqual(f.created,[]);
    f.request("raster",false);f.deliver();
    assert.deepEqual(f.created,[]);
});
test("visible request creates only the latest backend",()=>{
    const f=fixture(source);
    f.request("raster",true);f.request("graph",true);
    assert.deepEqual(f.created,[]);
    f.deliver();
    assert.deepEqual(f.created,[{name:"graph",serial:1}]);
    f.request("graph",true);f.deliver();
    assert.equal(f.created.length,1);
});
test("cache survives quality or visibility withdrawal and same-backend reveal",()=>{
    const f=fixture(source);
    f.request("raster",true);f.deliver();
    const original=f.values.renderer.sourceComponent;
    for(let i=0;i<30;i++){
        f.request("raster",false);f.deliver();
        f.request("raster",true);f.deliver();
        assert.equal(f.values.renderer.sourceComponent,original);
    }
    assert.equal(f.created.length,1);
});
test("hidden backend changes cannot instantiate an unused replacement",()=>{
    const f=fixture(source);
    f.request("raster",true);f.deliver();
    f.request("graph",false);f.deliver();
    assert.deepEqual(f.created,[{name:"raster",serial:1}]);
    f.request("raster",false);f.deliver();
    assert.equal(f.created.length,1);
    f.request("graph",true);f.deliver();
    assert.deepEqual(f.created,[{name:"raster",serial:1},{name:"graph",serial:2}]);
});
