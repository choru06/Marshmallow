// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const qml = fs.readFileSync(path.join(__dirname, "../apps/native/qml/Marshmallow/Kit/MallowSwitch.qml"), "utf8");
const scope = vm.createContext({});
// Exercise the actual QML binding and functions, not a copied implementation.
for (const name of ["foamWidth", "thumbLeft", "capsuleHeight"]) {
    const source = qml.match(new RegExp("    function " + name + "\\([^]*?\\n    }"));
    if (source) vm.runInContext(source[0], scope);
}
const binding = qml.match(/readonly property real paintedThumbWidth: ([^\n]+)/)[1];
const width = (p, span, stretch, active = true, spatial = true) => {
    Object.assign(scope, {paintedPosition:p, thumbSpan:span, motionActive:active, switchMotion:{stretch,spatial}});
    return vm.runInContext(binding, scope);
};
test("untouched external transition stretches only between detents", () => {
    assert.equal(width(0,20,.035),20);
    assert.equal(width(.5,20,.035),26);
    assert.equal(width(1,20,.035),20);
    assert.equal(width(.5,20,0),20);
    assert.equal(width(.5,26,.035),26);
    assert.equal(width(.5,26,.035,false),20);
    assert.equal(width(.5,26,.035,true,false),20);
});
test("contact and travel share one bounded area and mirrored track", () => {
    for (let i = 0; i <= 100; i++) {
        const p = i / 100;
        for (const span of [16,18,19,20,21,24,26,30]) {
            for (const stretch of [0,.01,.035,.16]) {
                const w = width(p,span,stretch);
                const h = scope.capsuleHeight(w);
                assert.ok(w >= 18 && w <= 26);
                assert.ok(h > 0 && h <= 28);
                assert.ok(Math.abs(w*h-(4-Math.PI)*Math.min(w,h)**2/4-100*Math.PI)<1e-8);
                const x = scope.thumbLeft(p,w,48);
                const reverse = scope.thumbLeft(1-p,w,48);
                assert.ok(x >= 4-1e-9 && x+w <= 44+1e-9);
                assert.ok(Math.abs(x + reverse + w - 48)<1e-8);
                assert.ok(Math.abs(w-width(1-p,span,stretch))<1e-8);
            }
        }
    }
});
test("nominal center is unchanged whenever expansion fits the inset", () => {
    for(let i=0;i<=100;i++){
        const p=i/100, w=width(p,20,.035);
        assert.ok(Math.abs(scope.thumbLeft(p,w,48)+w/2-(14+20*p))<1e-8);
    }
});
