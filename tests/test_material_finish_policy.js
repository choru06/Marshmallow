// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const P = require("./qml_js_loader")("MaterialFinishPolicy.js");
test("semantic, contrast and battery/simple policies dominate every finish", () => {
    for (const quality of ["simple","balanced","detail"])
    for (const hc of [false,true]) for (const preserve of [false,true])
    for (const reduce of [false,true]) for (const alpha of [0,0.2,0.9,1,NaN]) {
        const allowed = quality !== "simple" && !hc && !preserve && alpha > 0;
        assert.equal(P.glass(quality,hc,reduce,preserve,alpha), allowed && !reduce && alpha < 1);
        assert.equal(P.raster(quality,hc,preserve,alpha,"pudding",0.6,0.4,"none",0,0,0,200,80),allowed);
    }
});
test("no-op or cramped ornament-only recipes allocate no raster work", () => {
    for (const width of [0,1,99,100,600]) for (const height of [0,1,71,72,300])
    for (const gloss of [0,0.6]) for (const texture of [0,0.4])
    for (const ornaments of [0,0.5]) for (const strength of [0,0.5]) {
        const visible = width > 0 && height > 0 && (gloss > 0 || texture > 0 ||
            (width >= 100 && height >= 72 && ornaments > 0) || strength > 0);
        assert.equal(P.raster("balanced",false,false,1,"marshmallow",gloss,texture,
            "stars",ornaments,1,strength,width,height),visible);
    }
    assert.equal(P.raster("detail",false,false,1,"milk",1,1,"none",1,0,1,200,100),false);
});
