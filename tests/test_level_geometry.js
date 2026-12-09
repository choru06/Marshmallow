// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("LevelGeometry.js");

test("fill, endpoints, relative drag and grip agree in both directions", () => {
    for (const width of [1, 48, 240, 400, 1024]) {
        for (let i = 0; i <= 1000; ++i) {
            const p = i / 1000;
            for (const mirrored of [false, true]) {
                const x = (mirrored ? 1-p : p)*width;
                assert.ok(Math.abs(G.fraction(x, width, mirrored)-p)<1e-12);
                assert.ok(Math.abs(G.deltaFraction((mirrored?-1:1)*p*width,width,mirrored)-p)<1e-12);
                const fw = p*width;
                const start = G.fillStart(width,fw,mirrored);
                assert.ok(start>=0 && start+fw<=width+1e-12);
                if (fw >= 13) {
                    const grip = G.gripStart(width,fw,4,9,mirrored);
                    assert.ok(grip >= start-1e-12 && grip+4<=start+fw+1e-12);
                }
            }
        }
    }
});
test("wheel fractions never accumulate during another contact", () => {
    for (const sign of [-1,1]) {
        let remainder = 0;
        for (let i=0;i<4;++i) {
            const next=G.wheelStep(remainder,sign*30,false);
            assert.equal(next.steps,i===3?sign:0);
            remainder=next.remainder;
        }
        for (let i=0;i<100;++i) {
            const next=G.wheelStep(0.75,sign*120,true);
            assert.equal(next.steps,0);
            assert.equal(next.remainder,0);
        }
        assert.equal(G.wheelStep(0,sign*30,false).steps,0);
    }
});

test("observations distinguish retired writes from the latest echo and external input", () => {
    for (let sent=0;sent<=100;sent+=5) for (let earlier=0;earlier<=100;earlier+=5)
    for (let level=0;level<=100;level++) {
        const expected = Math.abs(level-sent)<=1 ? "ack"
            : Math.abs(level-earlier)<=1 ? "stale" : "observed";
        assert.equal(G.observationKind(level,sent,[earlier,sent]),expected);
        assert.equal(G.observationKind(level,sent,[]),"observed");
    }
    for (const level of [NaN,Infinity,undefined,null,"30"])
        assert.equal(G.observationKind(level,30,[30]),"invalid");
});

test("readout reserves endpoint and keeps separate lines within narrow geometry", () => {
    for (const width of [48,80,120,240,359,360,400,800])
    for (const caption of [0,20,100,350])
    for (const value of [20,48,100,300])
    for (const adaptive of [false,true]) {
        const p=G.readout(width,caption,value,adaptive);
        assert.ok(p.captionWidth>=0 && p.valueWidth>=0);
        assert.ok(p.leading+p.captionWidth<=width-p.trailing+1e-9);
        assert.ok(p.valueWidth<=width-2*p.trailing+1e-9);
        if (!p.separate) assert.ok(p.leading+p.captionWidth+p.valueWidth<=width-p.trailing+1e-9);
        if (!p.stacked) assert.ok(caption<=p.captionWidth);
    }
    assert.equal(G.readout(400,40,35,false).stacked,false);
    assert.equal(G.readout(240,40,35,true).stacked,true);
    assert.equal(G.readout(120,200,80,false).separate,true);
});
