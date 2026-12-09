const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../qml/Photos.qml"),"utf8");

function fixture(source, width=600,height=400) {
    const canvas={width,height,contentX:0,contentY:0,cancelled:0,cancelFlick(){this.cancelled++;}};
    const state={photoCanvas:canvas,zoom:1,host:{ready:true,busy:false},cropMode:false};
    const body=["zoomOffset","setInspectionZoom","wheelInspectionZoom"].map(name=>{
        const start=source.indexOf("    function "+name+"(");
        return start<0?"":source.slice(start,source.indexOf("\n    }",start)+6);
    }).join("\n");
    const api=new Function("state","with(state){"+body+";return {zoomOffset,setInspectionZoom,wheelInspectionZoom:typeof wheelInspectionZoom==='function'?wheelInspectionZoom:()=>false}}")(state);
    return {state,canvas,api};
}
function close(a,b){assert.ok(Math.abs(a-b)<1e-8, a+" != "+b);}
test("pointer zoom preserves the same content point, unlike center zoom",()=>{
    const f=fixture(source), {state,canvas,api}=f;
    assert.equal(api.wheelInspectionZoom(120,0,100,300),true);
    close(state.zoom,1.25);
    close((canvas.contentX+100)/state.zoom,100);
    close((canvas.contentY+300)/state.zoom,300);
    assert.equal(api.wheelInspectionZoom(-120,0,100,300),true);
    close(state.zoom,1);
    close(canvas.contentX,0);close(canvas.contentY,0);
});
test("fractional pixel delta is applied once and remains reversible",()=>{
    const f=fixture(source);
    assert.equal(f.api.wheelInspectionZoom(120,12,180,70),true);
    close(f.state.zoom,Math.pow(1.25,0.1));
    assert.equal(f.api.wheelInspectionZoom(-120,-12,180,70),true);
    close(f.state.zoom,1);
});
test("zoom bounds, crop, busy, unavailable and malformed events cannot mutate state",()=>{
    const f=fixture(source);
    for(const [angle,pixels,x,y] of [[0,0,1,1],[NaN,0,1,1],[120,0,NaN,1],[120,0,1,Infinity]])
        assert.equal(f.api.wheelInspectionZoom(angle,pixels,x,y),false);
    for(const change of [()=>f.state.cropMode=true,()=>f.state.host.busy=true,()=>f.state.host.ready=false]){
        change();
        assert.equal(f.api.setInspectionZoom(2),false);
        assert.equal(f.api.wheelInspectionZoom(120,0,10,10),false);
        f.state.cropMode=false;f.state.host.busy=false;f.state.host.ready=true;
    }
    assert.equal(f.api.setInspectionZoom(NaN),false);
    assert.equal(f.canvas.cancelled,0);
    assert.equal(f.api.wheelInspectionZoom(1e300,0,0,0),true);
    assert.equal(f.state.zoom,3);
    assert.equal(f.api.wheelInspectionZoom(120,0,0,0),false);
});
test("center and pointer anchors obey geometric clamping for all directions",()=>{
    const {api}=fixture(source);
    for(const extent of [120,320,1080]) for(const old of [1,1.25,2,3])
        for(const next of [1,1.5,2.5,3]) for(const fraction of [0,0.1,0.5,0.9,1])
            for(const pos of [0,extent*0.25,extent/2,extent]){
                const offset=extent*(old-1)*fraction;
                const expected=Math.max(0,Math.min(extent*(next-1),(offset+pos)*next/old-pos));
                close(api.zoomOffset(offset,extent,old,next,pos),expected);
            }
    close(api.zoomOffset(40,320,2,2.5),90);
});
