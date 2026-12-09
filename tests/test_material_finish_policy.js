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
