// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const qml = fs.readFileSync(path.join(__dirname, "../apps/native/qml/Marshmallow/Kit/MallowSwitch.qml"), "utf8");
const scope = vm.createContext({});
// Exercise the actual QML binding and functions, not a copied implementation.
for (const name of ["foamWidth", "thumbLeft", "capsuleHeight", "trackGeometry"]) {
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

test("constrained native switch scales a single contour without changing detents",()=>{
    for(const cw of [0,1,16,24,32,48,64,100,320])
    for(const ch of [0,1,16,28,44,48,72])
    for(const mirrored of [false,true])
    for(const p of [0,.1,.5,.9,1]){
        const g=scope.trackGeometry(cw,ch,8,8,8,8,mirrored);
        assert.ok(g.scale>=0&&g.scale<=1);
        assert.ok(g.x>=0&&g.x+g.width<=cw+1e-9);
        assert.ok(g.y>=0&&g.y+g.height<=ch+1e-9);
        for(const span of [18,20,26]){
            const w=width(p,span,.035),h=scope.capsuleHeight(w);
            const x=scope.thumbLeft(p,w,48)*g.scale;
            assert.ok(x>=0&&x+w*g.scale<=g.width+1e-9);
            assert.ok(h*g.scale<=g.height+1e-9);
            const area=(w*h-(4-Math.PI)*Math.min(w,h)**2/4)*g.scale*g.scale;
            assert.ok(Math.abs(area-100*Math.PI*g.scale*g.scale)<1e-8);
        }
    }
    assert.equal(scope.trackGeometry(64,48,8,8,8,8,false).scale,1);
    assert.equal(scope.trackGeometry(NaN,Infinity,8,8,8,8,false).scale,0);
});
