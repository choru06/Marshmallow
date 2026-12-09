// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const load = require("./qml_js_loader");
const M = load("ToolMath.js");
const P = load("ColorPreview.js");
test("mathematical and quantized contrast are never conflated", () => {
    const exact=M.contrast("#000000","#FFFFFF","41.62");
    const preview=P.comparison(exact,"#FFFFFF");
    assert.equal(exact.large,true);
    assert.equal(exact.compositeHex,"#959595");
    assert.equal(preview.large,false);
    assert.equal(preview.differs,true);
    assert.equal(P.comparison(M.contrast("#000000","#FFFFFF",100),"#FFFFFF").differs,false);
    assert.equal(P.comparison(null,"#FFFFFF"),null);
    assert.equal(P.comparison(exact,"oops"),null);
});
test("8-bit preview classification equals opaque contrast of its actual swatch", () => {
    for(const front of ["#000000","#FFFFFF","#008580","#493239","#FF0022","#ABCDEF"])
        for(const back of ["#000000","#FFFFFF","#FFF8F8","#123456"])
            for(let alpha=0;alpha<=1000;alpha++){
                const r=M.contrast(front,back,String(alpha/10));
                const p=P.comparison(r,back);
                const independent=M.contrast(r.compositeHex,back,100);
                assert.equal(p.value,independent.value);
                assert.equal(p.aa,independent.aa);
                assert.equal(p.large,independent.large);
                assert.equal(p.aaa,independent.aaa);
                assert.equal(p.differs,r.aa!==p.aa||r.large!==p.large||r.aaa!==p.aaa);
            }
});

test("color action identity uses only the actual operation inputs",()=>{
    const front=M.color("#000000"),back=M.color("#FFFFFF"),other=M.color("#EEEEEE");
    const rgba=M.rgba(front.hex,"50"),result=M.contrast(front.hex,back.hex,"50");
    const suggestion={ok:true,changed:true,hex:"#000000",text:"4.5:1"};
    for (const kind of ["HEX","RGB","HSL","RGBA","composite","suggestion"]) {
        const identity=P.actionIntent(kind,"hex",front,back,rgba,result,suggestion,true);
        assert.ok(identity);
        assert.equal(P.actionIntent(kind,"hex",front,back,rgba,result,suggestion,false),"");
        assert.notEqual(P.actionIntent(kind,"rgb",front,back,rgba,result,suggestion,true),identity);
        const altered=P.actionIntent(kind,"hex",front,other,rgba,result,suggestion,true);
        assert.equal(altered===identity,!["composite","suggestion"].includes(kind));
        const changedAlpha=P.actionIntent(kind,"hex",front,back,M.rgba(front.hex,"51"),result,suggestion,true);
        assert.equal(changedAlpha===identity,["HEX","RGB","HSL"].includes(kind));
        assert.notEqual(P.actionIntent(kind,"hex",M.color("#010000"),back,rgba,result,suggestion,true),identity);
    }
    assert.equal(P.actionIntent("unknown","hex",front,back,rgba,result,suggestion,true),"");
});
