// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const layout = require("./qml_js_loader.js")("WidgetLayout.js");
const rect = (x,y,width,height) => ({x,y,width,height});
const plain = value => JSON.parse(JSON.stringify(value));
const pixels = (r,w,h) => plain(layout.pixelInputRect(r,w,h));
const contains = (r,x,y) => x >= r.x && x < r.x+r.width && y >= r.y && y < r.y+r.height;

test("desktop card masks leave gutters and ragged column tails clickable", () => {
    const result = layout.fit(["a","b","c"],{a:100,b:70,c:110},190,2,12);
    const positions = layout.physicalPositions(result,120,12,false,false);
    const regions = result.shown.map(id => pixels(rect(16+positions[id].x,16+positions[id].y,120,result.heights[id]),280,214));
    const hit = (x,y) => regions.some(r => contains(r,x,y));
    assert.equal(hit(17,17),true);
    assert.equal(hit(142,50),false); // horizontal gutter
    assert.equal(hit(50,120),false); // vertical gutter
    assert.equal(hit(160,180),false); // short column tail
    assert.equal(hit(160,20),true);
    assert.equal(hit(1,1),false); // transparent panel padding
});

test("integer regions clip to the surface and never turn empty geometry into input", () => {
    assert.deepEqual(pixels(rect(-2.2,4.3,10.2,8.4),10,10),rect(0,4,8,6));
    assert.deepEqual(pixels(rect(4.2,5.4,0.3,0.4),20,20),rect(4,5,1,1));
    for (const invalid of [null,rect(1,1,0,20),rect(1,1,20,-1),rect(NaN,0,20,20),rect(0,0,Infinity,20),rect(30,30,20,20)])
        assert.deepEqual(pixels(invalid,20,20),rect(0,0,0,0));
    assert.deepEqual(pixels(rect(0,0,20,20),0,20),rect(0,0,0,0));
});

test("fractional translated card bounds retain every intersecting logical pixel", () => {
    for (const x of [-15.75,-0.5,0,0.25,9.9,18.9])
    for (const y of [-15.75,-0.5,0,0.25,9.9,18.9])
    for (const w of [0.2,1,5.5,20,40])
    for (const h of [0.2,1,5.5,20,40]) {
        const region = pixels(rect(x,y,w,h),20,20);
        for (let py=0;py<20;py++) for (let px=0;px<20;px++) {
            const intersects = px < x+w && px+1 > x && py < y+h && py+1 > y;
            assert.equal(contains(region,px,py),intersects);
        }
    }
});
