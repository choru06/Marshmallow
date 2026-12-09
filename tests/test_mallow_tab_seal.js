// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname, "../apps/native/qml/Marshmallow/Kit/MallowTabButton.qml"), "utf8");
const ctx = vm.createContext({});
const source = qml.match(/    function sealPose\([^]*?\n    }/);
assert.ok(source);
vm.runInContext(source[0], ctx);
test("committed tab seal stays in the reserved padding at all widths", () => {
    for(const w of [0,1,12,20,48,80,320,NaN])for(const h of [0,1,4,16,48,96,NaN])
    for(const p of [0,2,4,6,8,24,NaN])for(const d of [-1,0,.5,1,2,NaN])for(const spatial of [true,false]){
        const a=ctx.sealPose(w,h,p,d,spatial), W=Number.isFinite(w)?w:0,H=Number.isFinite(h)?h:0;
        assert.ok(Object.values(a).every(Number.isFinite));
        assert.ok(a.x>=0&&a.y>=0&&a.x+a.width<=W+1e-9&&a.y+a.height<=H+1e-9);
        assert.ok(a.width<=30&&a.height<=3);
        if(a.height>=2)assert.ok(a.y+1e-9>=H-p);
    }
});
test("pressure changes only the decorative seal, reduced motion keeps a static seal",()=>{
    assert.equal(ctx.sealPose(48,48,8,0,true).width,24);
    assert.equal(ctx.sealPose(48,48,8,1,true).width,30);
    assert.equal(ctx.sealPose(48,48,8,1,false).width,24);
    assert.match(qml,/visible: control\.checked && width >= 4/);
});
