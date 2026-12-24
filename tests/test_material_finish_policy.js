// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const P = require("./qml_js_loader")("mallow-kit/MaterialFinishPolicy.js");
test("semantic, contrast and battery/simple policies dominate every finish", () => {
    for (const quality of ["simple","balanced","detail"])
    for (const hc of [false,true]) for (const preserve of [false,true])
    for (const reduce of [false,true]) for (const alpha of [0,0.2,0.9,1,NaN]) {
        const allowed = quality !== "simple" && !hc && !preserve && alpha > 0;
        assert.equal(P.glass(quality,hc,reduce,preserve,alpha), allowed && !reduce && alpha < 1);
        assert.equal(P.raster(quality,hc,preserve,alpha,"pudding","none",0),allowed);
    }
});
test("only selected recipes need a raster; strength edits do not toggle its lifetime", () => {
    for (const material of ["milk","marshmallow","pudding"]) for (const decoration of ["none","pearls"])
    for (const effects of [0,1,2]) {
        assert.equal(P.raster("balanced",false,false,1,material,decoration,effects),
            material !== "milk" || decoration !== "none" || effects > 0);
    }
});

test("unpresented windows and zero-contribution shadows cannot schedule raster work", () => {
    for (const visible of [false,true,undefined]) for (const window of [false,true,undefined])
        assert.equal(P.presented(visible,window),visible===true && window===true);
    for (const presentation of [false,true]) for (const quality of ["simple","balanced","detail"])
        for (const strength of [0,.01,.5,1,-1,NaN,Infinity])
            for (const depth of [0,.05,.55,1.5,-1,NaN,Infinity])
                assert.equal(P.shadowRaster(presentation,quality,strength,depth),
                    presentation && quality!=="simple" && Number.isFinite(strength) && strength>0
                    && Number.isFinite(depth) && depth>0);
});

test("only contributing channels enter the paint key; clearing is a real transition",()=>{
    const paint=(s,fill=true,dark=false,accent="#AABBCC",detail=false)=>P.paintKey(s,fill,dark,accent,"#CCDDEE","#112233",detail);
    for(const material of ["milk","glass","pudding","wallpaper","marshmallow","pearl"])
    for(const deco of ["none","pearls"])
    for(const layers of [[],["prism"],["sugar","foil"]])
    for(const gloss of [0,.6])for(const texture of [0,.8])
    for(const ornaments of [0,.5])for(const effect of [0,.7])
    for(const [w,h] of [[0,100],[90,60],[100,72],[240,150]]) {
        const s=P.channels(material,deco,layers,gloss,texture,ornaments,effect,w,h);
        const geometry=w>0&&h>0;
        const base=geometry&&["glass","pudding","marshmallow","pearl"].includes(material)&&(gloss>0||texture>0);
        const decorated=geometry&&w>=100&&h>=72&&deco!=="none"&&ornaments>0;
        const layered=geometry&&layers.length>0&&effect>0;
        assert.equal(P.contributes(s),base||decorated||layered);
        assert.equal(s.material,base?material:"");
        assert.equal(s.gloss,base?gloss:0);
        assert.equal(s.texture,base?texture:0);
        assert.equal(s.decoration,decorated?deco:"none");
        assert.equal(s.ornaments,decorated?ornaments:0);
        assert.equal(s.layers.length,layered?layers.length:0);
        assert.equal(s.strength,layered?effect:0);
        assert.equal(paint(s)==="",!(base||decorated||layered));
        assert.equal(paint(s,false),"");
        if(!base&&!decorated&&!layered) assert.equal(paint(s,true,true,"#FF0000",true),"");
        if(base||decorated||layered) assert.notEqual(paint(s,true,true),paint(s));
    }
    const empty=P.channels("marshmallow","none",[],0,0,1,1,240,150);
    const live=P.channels("marshmallow","none",[],0,.6,0,0,240,150);
    assert.notEqual(paint(empty),paint(live));
    assert.equal(paint(empty),paint(P.channels("marshmallow","none",[],0,0,0,0,240,150)));
    assert.equal(paint(live),paint(P.channels("marshmallow","none",[],0,.6,1,1,240,150)));
    assert.equal(P.contributes(P.channels("glass","pearls",["sugar"],NaN,Infinity,-1,NaN,240,150)),false);
});
