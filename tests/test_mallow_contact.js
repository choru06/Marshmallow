// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const C = require("./qml_js_loader")("../apps/native/qml/Marshmallow/Kit/MallowContact.js");
const P = require("./qml_js_loader")("PointerPullLogic.js");

test("normalized contacts remain finite and bounded at every extent", () => {
    for (const x of [-100,0,1,20,48,100,NaN,Infinity])
    for (const y of [-100,0,1,20,48,100,NaN,Infinity])
    for (const w of [0,1,48,200,NaN]) for (const h of [0,1,48,200,NaN]) {
        const p = C.position(x,y,w,h);
        const axis = (v,e) => Number.isFinite(v) && Number.isFinite(e) && e>0 ? Math.max(0,Math.min(1,v/e)) : .5;
        assert.equal(p.x,axis(x,w));
        assert.equal(p.y,axis(y,h));
    }
});
test("invisible, semantic or zero-strength finishes never start a light clock", () => {
    for (const a of [false,true]) for (const s of [false,true])
    for (const t of [false,true]) for (const m of [false,true])
    for (const w of [0,7,8,48,NaN]) for (const h of [0,7,8,48,NaN])
    for (const g of [0,.6,1,NaN]) for (const k of [0,.45,1,NaN]) {
        assert.equal(C.allowed(a,s,t,m,w,h,g,k),
            a&&s&&t&&m&&w>=8&&h>=8&&(g>0||k>0));
    }
});
test("shared shell light weights distinguish left, right, bottom and centred contact", () => {
    const l=P.contactRimPose(.1,.5,1,0,.6,.45);
    const r=P.contactRimPose(.9,.5,1,0,.6,.45);
    const c=P.contactRimPose(.5,.5,1,0,.6,.45);
    const b=P.contactRimPose(.5,.95,1,0,.6,.45);
    assert.ok(l.leftShade>0&&l.rightLight>0);
    assert.ok(r.rightShade>0&&r.leftLight>0);
    assert.equal(l.leftShade,r.rightShade);
    assert.equal(l.rightLight,r.leftLight);
    assert.equal(c.leftShade+c.rightShade+c.leftLight+c.rightLight,0);
    assert.ok(b.topLight>c.topLight&&b.bottomShade>c.bottomShade);
});
