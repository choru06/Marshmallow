// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("../apps/native/qml/Marshmallow/Kit/MallowDialogGeometry.js");
test("message budget never spends reserved action and header space", () => {
    for (const h of [0,240,360,440,720,1200])
        for (const header of [0,48,96])
            for (const footer of [0,72,128,200]) {
                const result=G.bodyBudget(h,header,footer,16,8,16);
                assert.equal(result,Math.max(0,h-header-footer-80));
            }
    assert.equal(G.bodyBudget(NaN,48,72,16,8,16),0);
});
test("all keyboard commands stay in the scroll extent including a nonzero origin", () => {
    for (const origin of [-20,0,50])
        for (const extent of [0,100,1000])
            for (const viewport of [0,48,300,1200])
                for (const current of [-100,0,50,500,10000,NaN]) {
                    const high=origin+Math.max(0,extent-viewport);
                    for (const command of ["home","end","up","down","pageUp","pageDown","unknown"]) {
                        const y=G.scrollTarget(origin,extent,viewport,current,command);
                        assert.ok(Number.isFinite(y)&&y>=origin&&y<=high);
                    }
                    assert.equal(G.scrollTarget(origin,extent,viewport,current,"home"),origin);
                    assert.equal(G.scrollTarget(origin,extent,viewport,current,"end"),high);
                }
});
