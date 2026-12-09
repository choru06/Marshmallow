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
            const next=G.wheelStep(90,sign*120,true);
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

test("high-resolution wheel emits exactly on the 120-unit boundary in either direction", () => {
    for (const sign of [-1,1]) for (const size of [1,2,3,4,5,6,8,10,12,15,20,24,30,40,60,120]) {
        let remainder = 0;
        for (let i = 1; i <= 240 / size; ++i) {
            const next = G.wheelStep(remainder, sign * size, false);
            assert.equal(next.steps, i * size % 120 === 0 ? sign : 0);
            assert.equal(next.remainder, sign * (i * size % 120) || 0);
            remainder = next.remainder;
        }
    }
});
test("signed wheel stream conserves angle units across reversals and multi-notch input", () => {
    let seed = 73, remainder = 0;
    for (let i = 0; i < 100000; ++i) {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        const delta = seed % 961 - 480;
        const total = remainder + delta;
        const next = G.wheelStep(remainder, delta, false);
        assert.equal(next.steps * 120 + next.remainder, total);
        assert.ok(Math.abs(next.remainder) < 120);
        assert.ok(next.remainder === 0 || Math.sign(next.remainder) === Math.sign(total));
        remainder = next.remainder;
    }
    for (const [rest,delta] of [[NaN,20],[120,20],[0,NaN],[0,Infinity],[0,1.5],[0,Number.MAX_SAFE_INTEGER+1]]) {
        const next = G.wheelStep(rest, delta, false);
        assert.equal(next.steps,0);
        assert.equal(next.remainder,0);
    }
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

test("readout is finite at transient collapsed widths",()=>{
    for(const width of [0,1,12,24,32,NaN,Infinity]){
        const p=G.readout(width,NaN,20,false);
        const w=Number.isFinite(width)?width:0;
        assert.ok(Object.values(p).every(x=>typeof x==="boolean"||Number.isFinite(x)));
        assert.ok(p.leading+p.captionWidth+p.trailing<=w+1e-9);
        assert.ok(p.margin+p.icon<=w+1e-9);
    }
});

test("wheel endpoints discard outward debt but preserve inward fractions", () => {
    for (const sign of [-1,1]) {
        const min=sign<0, max=sign>0;
        for (let i=1;i<120;i++) {
            const outward=G.wheelStep(0,sign*i,false,min,max);
            assert.equal(outward.remainder,0);
            assert.equal(outward.steps,0);
            const inward=G.wheelStep(0,-sign*i,false,min,max);
            assert.equal(inward.remainder,-sign*i);
            assert.equal(inward.steps,0);
            const reverse=G.wheelStep(inward.remainder,-sign*(120-i),false,min,max);
            assert.equal(reverse.steps,-sign);
            assert.equal(reverse.remainder,0);
        }
        assert.equal(G.wheelStep(sign*90,-sign*120,false,min,max).steps,-sign);
        assert.equal(G.wheelStep(0,sign*240,false,min,max).steps,0);
    }
});
test("elastic grip conserves its rounded area and stays inside the fill", () => {
    const corner = 1 - Math.PI / 4;
    for (let i = 0; i <= 600; ++i) {
        const h = 20 + i / 100;
        const w = G.gripWidth(h, true);
        assert.ok(w >= 2.9 && w <= 4);
        assert.ok(Math.abs(w * h - corner * w * w - (80 - corner * 16)) < 1e-9);
        assert.equal(G.gripWidth(h, false), 4);
        for (const rtl of [true, false]) {
            const x = G.gripStart(240, 48, w, 9, rtl);
            const start = G.fillStart(240, 48, rtl);
            assert.ok(x >= start && x + w <= start + 48);
        }
    }
    for (const h of [NaN, Infinity, -1, 0, 20]) assert.equal(G.gripWidth(h, true), 4);
    assert.equal(G.gripWidth(100, true), G.gripWidth(26, true));
});
test("only a presented usable control may accept writes", () => {
    for (let flags = 0; flags < 8; ++flags)
        assert.equal(G.canInteract(...[0,1,2].map(i => !!(flags & (1 << i)))), flags === 7);
    assert.equal(G.canInteract(true, true, undefined), false);
});
