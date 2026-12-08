// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");
const P = load("PreviewPolicy.js");
test("partial recipe retains accessibility and explicit complete draft wins", () => {
    for (const high of [false,true])
        for (const reduce of [false,true])
            for (const draftHigh of [undefined,false,true])
                for (const draftReduce of [undefined,false,true]) {
                    const source={highContrast:draftHigh,reduceTransparency:draftReduce,material:"glass"};
                    const next=P.options(source,high,reduce);
                    assert.equal(next.highContrast,draftHigh===undefined?high:draftHigh);
                    assert.equal(next.reduceTransparency,draftReduce===undefined?reduce:draftReduce);
                    assert.equal(source.highContrast,draftHigh);
                    assert.equal(source.reduceTransparency,draftReduce);
                }
});
test("glass adjustment is restricted to normal palette ink and respects role overrides", () => {
    for (const high of [false,true])
        for (const mode of ["palette","accent","custom"])
            for (const material of ["glass","milk"])
                for (const override of ["glass","milk"]) {
                    const v={highContrast:high,colorMode:mode,material,surfaceMaterials:{panel:override}};
                    assert.equal(P.glassInk(v),!high && mode==="palette" && (material==="glass" || override==="glass"));
                }
    assert.equal(P.mode({customColorsEnabled:true}),"custom");
    assert.equal(P.mode({accentMode:"custom"}),"accent");
    assert.equal(P.mode({}),"palette");
});
