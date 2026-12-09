// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const dial = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/IslandTimerDial.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), dial);
const plain = value => JSON.parse(JSON.stringify(value));

test("timer dial uses actual elapsed fraction and distinguishes pause", () => {
    for (const fraction of [0, 0.01, 0.25, 0.5, 0.75, 0.99, 1]) {
        for (const paused of [false, true]) {
            assert.deepEqual(plain(dial.pose("timer", fraction, paused)),
                {fraction, sweep: fraction * 360, paused});
        }
    }
});

test("invalid readings fall back to the original icon instead of inventing progress", () => {
    for (const progress of [undefined, null, NaN, Infinity, -Infinity, -0.01, 1.01, "0.5"]) {
        assert.equal(dial.pose("timer", progress, false), null);
    }
});

test("other primary activities and completed timers retain their existing glyphs", () => {
    for (const kind of ["", "finished", "media", "volume", "notice", null]) {
        assert.equal(dial.pose(kind, 0.5, false), null);
    }
});

test("progress paint stays finite, bounded and rounded even at tiny fills", () => {
    for (const w of [0, 1, 4, 8, 48, 180, NaN, Infinity, -1]) {
        for (const h of [0, 1, 4, 8, 16, NaN, Infinity, -1]) {
            for (const f of [NaN, Infinity, -1, 0, .001, .1, .5, .999, 1, 2]) {
                const p = dial.trackGeometry(w, h, f);
                const width = Number.isFinite(w) ? Math.max(0, w) : 0;
                const height = Number.isFinite(h) ? Math.max(0, h) : 0;
                const fraction = Number.isFinite(f) ? Math.max(0, Math.min(1, f)) : 0;
                assert.equal(p.width, width * fraction);
                assert.equal(p.radius, Math.min(p.width, height) / 2);
                assert.equal(p.highlightVisible, p.width >= 8 && height >= 6);
                assert.ok(p.highlightWidth >= 0 && p.highlightWidth <= p.width);
            }
        }
    }
});

test("rounded timer paint has the exact angular interval through bead, arc and seam",()=>{
    const cap=Math.asin(1/7)*180/Math.PI;
    const oldOverhang=2*cap;
    assert.ok(oldOverhang>16);
    for(let i=0;i<=36000;i++){
        const angle=i/100,p=dial.ringPose(angle);
        if(angle===0){assert.equal(p.kind,"empty");continue}
        if(angle===360){assert.equal(p.kind,"full");continue}
        if(p.kind==="bead"){
            assert.ok(p.diameter>0&&p.diameter<=2+1e-10);
            assert.ok(Math.abs(Math.hypot(p.dotX-9,p.dotY-9)-7)<1e-10);
            const center=Math.atan2(p.dotX-9,9-p.dotY)*180/Math.PI;
            const half=Math.asin(p.diameter/14)*180/Math.PI;
            assert.ok(Math.abs(center-half)<1e-10);
            assert.ok(Math.abs(center+half-angle)<1e-10);
        }else{
            assert.equal(p.kind,"arc");
            assert.ok(p.sweep>0);
            assert.ok(Math.abs(p.start-cap+90)<1e-10);
            assert.ok(Math.abs(p.start+p.sweep+cap+90-angle)<1e-10);
        }
    }
    const boundary=dial.ringPose(2*cap);
    assert.equal(boundary.kind,"bead");
    assert.ok(Math.abs(boundary.diameter-2)<1e-10);
    assert.ok(dial.ringPose(2*cap+1e-6).sweep<2e-6);
    for(const invalid of [NaN,Infinity,-1,undefined,null,"30"])assert.equal(dial.ringPose(invalid).kind,"empty");
    assert.equal(dial.ringPose(359.99).kind,"arc");
});
