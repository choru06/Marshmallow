// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("../apps/native/qml/Marshmallow/Kit/MallowDialogGeometry.js");

test("opening animation completion preserves real descendants only", () => {
    const popup = {visible:true,enabled:true};
    const body = {parent:popup,visible:true,enabled:true};
    const header = {parent:popup,visible:true,enabled:true};
    const footer = {parent:popup,visible:true,enabled:true};
    const roots = [body,header,footer];
    for (const root of roots) {
        const a = {parent:root,visible:true,enabled:true};
        const b = {parent:a,visible:true,enabled:true};
        assert.equal(G.focusWithin(root,roots),true);
        assert.equal(G.focusWithin(a,roots),true);
        assert.equal(G.focusWithin(b,roots),true);
        for (const state of ["visible","enabled"]) {
            a[state]=false;
            assert.equal(G.focusWithin(b,roots),false);
            a[state]=true;
            root[state]=false;
            assert.equal(G.focusWithin(b,roots),false);
            root[state]=true;
        }
    }
    for (const item of [null,popup,{parent:popup,visible:true,enabled:true},
        {parent:{visible:true,enabled:true},visible:true,enabled:true}])
        assert.equal(G.focusWithin(item,roots),false);
    assert.equal(G.focusWithin(body,null),false);
});
