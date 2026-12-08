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
