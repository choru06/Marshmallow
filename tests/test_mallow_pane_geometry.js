// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("../apps/native/qml/Marshmallow/Kit/MallowPaneGeometry.js");
test("adaptive geometry is bounded, mirrored and preserves minimum detail width", () => {
    for (const w of [0,1,320,531,532,719,720,721,800,1024,4096])
        for (const nav of [0,180,252,500,10000,NaN])
            for (const mirror of [false,true]) {
                const p=G.geometry(w,720,nav,200,320,12,mirror);
                assert.equal(p.compact,w<720);
                if(p.compact) {
                    assert.equal(p.navX,0);
                    assert.equal(p.detailX,0);
                    assert.equal(p.navWidth,w);
                    assert.equal(p.detailWidth,w);
                } else {
                    assert.ok(p.navWidth>=200 && p.detailWidth>=320);
                    assert.equal(p.navWidth+p.detailWidth+12,w);
                    assert.equal(p.navX,mirror?p.detailWidth+12:0);
                    assert.equal(p.detailX,mirror?0:p.navWidth+12);
                }
            }
});
test("custom breakpoint cannot create an unusable split and invalid size is safe", () => {
    assert.equal(G.geometry(531,100,252,200,320,12,false).compact,true);
    assert.equal(G.geometry(532,100,252,200,320,12,false).compact,false);
    assert.equal(G.geometry(NaN,720,252,200,320,12,true).navWidth,0);
    assert.equal(G.geometry(-1,720,252,200,320,12,true).detailWidth,0);
});
