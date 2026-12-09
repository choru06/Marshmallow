// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const timeline = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/MediaTimeline.js'), 'utf8')
    .replace(/^\.pragma library\s*$/m, ''), timeline);

test('fill ends at the handle center in both layout directions, including narrow tracks', () => {
    for (const width of [0, 1, 8, 20, 21, 48, 160, 320, 1920]) {
        for (const fraction of [0, 0.01, 0.25, 0.5, 0.9, 1]) {
            for (const mirrored of [false, true]) {
                const p = timeline.geometry(width, 20, fraction, mirrored);
                assert.ok(p.handleSize >= 0 && p.handleSize <= 20 && p.handleSize <= width);
                assert.ok(p.handleX >= 0 && p.handleX + p.handleSize <= width + 1e-9);
                assert.ok(p.fillWidth >= 0 && p.fillX >= p.railX);
                assert.ok(p.fillX + p.fillWidth <= p.railX + p.railWidth + 1e-9);
                assert.ok(Math.abs((mirrored ? p.fillX : p.fillX + p.fillWidth)
                    - (p.handleX + p.handleSize / 2)) < 1e-9);
                if (fraction === 0) assert.equal(p.fillWidth, 0);
                if (fraction === 1) assert.equal(p.fillWidth, p.railWidth);
                const reverse = timeline.geometry(width, 20, fraction, !mirrored);
                assert.ok(Math.abs(p.center + reverse.center - width) < 1e-9);
            }
        }
    }
});

test('the observed position marker appears only for a separated valid preview', () => {
    for (const mirrored of [false, true]) {
        const actual = timeline.geometry(300,20,0.25,mirrored);
        const preview = timeline.geometry(300,20,0.75,mirrored);
        assert.equal(timeline.showOrigin(true, actual, preview), true);
        assert.equal(timeline.showOrigin(false, actual, preview), false);
        assert.equal(timeline.showOrigin(true, actual, actual), false);
        assert.equal(timeline.showOrigin(true, timeline.geometry(20,20,0,mirrored),
            timeline.geometry(20,20,1,mirrored)), false);
    }
});

test('invalid geometry and out-of-range positions are bounded', () => {
    for (const width of [NaN,Infinity,-20,0]) {
        const p = timeline.geometry(width,20,0.5,false);
        assert.equal(p.railWidth,0);
        assert.equal(p.center,0);
    }
    for (const fraction of [NaN,Infinity,-1,0,1,2]) {
        const p = timeline.geometry(100,20,fraction,false);
        assert.ok(p.center >= 10 && p.center <= 90);
    }
});

test("short clips fill the exact duration and duration revisions revoke a seek", () => {
    for (const duration of [0.001,0.125,0.5,0.99,1,240,86400]) {
        assert.equal(timeline.sliderEnd(duration), duration);
        for (let i=0;i<=1000;i++) {
            const target=duration*i/1000;
            assert.equal(timeline.validDestination(duration,duration,Math.min(target,duration)),true);
            assert.equal(timeline.validDestination(duration,duration*2,target),false);
        }
        for (const target of [-1,duration+1,NaN,Infinity,undefined])
            assert.equal(timeline.validDestination(duration,duration,target),false);
    }
    for (const duration of [0,-1,NaN,Infinity,undefined]) {
        assert.equal(timeline.sliderEnd(duration),1);
        assert.equal(timeline.validDestination(duration,duration,0),false);
    }
});

test('a preview ribbon spans the actual and draft centers, not the whole played range', () => {
    for (const width of [0, 1, 20, 21, 48, 160, 320, 1920]) {
        for (const actual of [0, .1, .25, .5, .75, 1]) {
            for (const draft of [0, .1, .25, .5, .75, 1]) {
                for (const mirrored of [false, true]) {
                    const a = timeline.geometry(width, 20, actual, mirrored);
                    const b = timeline.geometry(width, 20, draft, mirrored);
                    const p = timeline.previewRibbon(true, a, b, true);
                    assert.equal(p.visible, timeline.showOrigin(true, a, b));
                    if (!p.visible) {
                        assert.equal(p.width, 0);
                        continue;
                    }
                    assert.equal(p.x, Math.min(a.center, b.center));
                    assert.equal(p.width, Math.abs(a.center - b.center));
                    assert.ok(p.x >= a.railX && p.x + p.width <= a.railX + a.railWidth + 1e-9);
                    assert.ok(p.height >= 8 && p.height <= 14);
                    assert.equal(timeline.previewRibbon(true, a, b, false).height, 8);
                    assert.equal(timeline.previewRibbon(false, a, b, true).visible, false);
                    const reverse = timeline.previewRibbon(true,
                        timeline.geometry(width, 20, actual, !mirrored),
                        timeline.geometry(width, 20, draft, !mirrored), true);
                    assert.ok(Math.abs(p.x + reverse.x + p.width - width) < 1e-9);
                }
            }
        }
    }
    for (const bad of [null, {}, {center: NaN, railWidth: 100}]) {
        assert.equal(timeline.previewRibbon(true, bad, timeline.geometry(320,20,.75,false), true).visible, false);
    }
});

test("only presented, usable media can acquire or commit a seek", () => {
    for(let bits=0;bits<32;bits++) {
        const flags=Array.from({length:5},(_,i)=>!!(bits&(1<<i)));
        assert.equal(timeline.canInteract(...flags),bits===31);
    }
    for(let bits=0;bits<32;bits++) {
        const flags=Array.from({length:5},(_,i)=>!!(bits&(1<<i)));
        for(const duration of [0,120,240,NaN])
            for(const destination of [-1,0,120,240,241,NaN])
                assert.equal(timeline.canCommit(...flags,240,duration,destination),
                    bits===29 && duration===240 && destination>=0 && destination<=240);
    }
    assert.equal(timeline.canInteract(true,true,undefined,true,true),false);
});

test("foam scrub conserves rounded silhouette area, bounds rebound and respects motion strength", () => {
    for (const d of [0, 1, 8, 14, 20]) {
        for (const strength of [0, .005, .0175, .035, .16, Infinity, NaN]) {
            for (let i = -60; i <= 240; i++) {
                const p = timeline.foamPose(d, i / 100, strength);
                const area = p.width * p.height - (4 - Math.PI) * p.radius * p.radius;
                assert.ok(Math.abs(area - Math.PI * d * d / 4) < 1e-9);
                assert.ok(p.width >= d * .945 - 1e-9 && p.width <= d * 1.22 + 1e-9);
                assert.ok(p.height >= 0 && p.height <= d * 1.2 + 1e-9);
                assert.ok(p.contact >= 0 && p.contact <= 1);
                if (!strength || !Number.isFinite(strength)) {
                    assert.equal(p.width, d);
                    assert.ok(Math.abs(p.height - d) < 1e-9);
                }
            }
        }
    }
    const held = timeline.foamPose(20, 1, .035);
    assert.ok(held.width > 24 && held.height < 16);
    const rebound = timeline.foamPose(20, -.25, .035);
    assert.ok(rebound.width < 20 && rebound.height > 20);
    assert.equal(rebound.contact, 0);
    assert.equal(timeline.foamPose(20, NaN, .035).width, 20);
    assert.equal(timeline.foamPose(Infinity, 1, .035).width, 0);
});
