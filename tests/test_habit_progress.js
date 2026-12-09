// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("HabitProgress.js");

test("fraction is bounded for unknown, invalid and saturated readings", () => {
    for (const count of [undefined,null,NaN,Infinity,-Infinity,-1,0,1,2,8,99,"2"])
        for (const goal of [undefined,null,NaN,Infinity,-1,0,1,2,8,99,"8"]) {
            const p=G.fraction(count,goal);
            assert.ok(Number.isFinite(p) && p>=0 && p<=1);
            if (!Number.isFinite(count) || !Number.isFinite(goal) || goal<=0) assert.equal(p,0);
            else assert.equal(p,Math.max(0,Math.min(1,count/goal)));
        }
});

test("the pending interval is bounded, reversible, and mirrored without changing direction", () => {
    for (const width of [NaN,Infinity,-10,0,1,8,14,48,320,1024])
        for (const saved of [NaN,-1,0,.1,.25,.5,.9,1,2])
            for (const proposed of [NaN,-1,0,.1,.25,.5,.9,1,2]) {
                const a=G.span(width,saved,proposed,false);
                const b=G.span(width,saved,proposed,true);
                const w=Number.isFinite(width)?Math.max(0,width):0;
                const from=G.fraction(saved,1), to=G.fraction(proposed,1);
                assert.equal(a.direction,Math.sign(to-from));
                assert.equal(a.direction,b.direction);
                assert.equal(a.width,b.width);
                assert.ok(a.x>=0 && a.x+a.width<=w+1e-9);
                assert.ok(b.x>=0 && b.x+b.width<=w+1e-9);
                assert.ok(Math.abs(a.x+b.x+a.width-w)<1e-9);
                assert.equal(a.markVisible,a.width>=14);
                assert.equal(a.markVisible,b.markVisible);
                const reverse=G.span(width,proposed,saved,false);
                assert.equal(reverse.direction || 0,-a.direction || 0);
                assert.equal(reverse.width,a.width);
                assert.equal(reverse.x,a.x);
            }
});
