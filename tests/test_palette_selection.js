// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const P = require("./qml_js_loader")("PaletteSelection.js");
test("a saved pair is confirmed only against the exact custom snapshot", () => {
    const pairs=[{accent:"#226688",tint:"#DDB0EA"},{accent:"#934358",tint:"#F5CEDB"}];
    for(const a of pairs)
        for(const b of pairs)
            for(const mode of ["palette","accent","custom",undefined])
                for(const lower of [false,true]) {
                    const snapshot={colorMode:mode,customAccent:lower?b.accent.toLowerCase():b.accent,
                        customTint:lower?b.tint.toLowerCase():b.tint};
                    assert.equal(P.matchesSaved(a,snapshot),a===b && mode==="custom");
                }
    assert.equal(P.matchesSaved(null,{}),false);
    assert.equal(P.matchesSaved(pairs[0],null),false);
});
test("pointer release cannot redirect a held choice or revive invalidation", () => {
    const a={accent:"#226688",tint:"#DDB0EA"}, b={accent:"#934358",tint:"#F5CEDB"};
    for(const pressed of [null,a,b])
        for(const current of [null,a,b])
            for(const invalidated of [false,true])
                assert.equal(P.canCommit(pressed,current,invalidated),
                    !!current&&!invalidated&&(!pressed||pressed===current));
    assert.equal(P.canCommit(a,{...a},false),true);
    assert.equal(P.canCommit(a,{...a},true),false);
});
