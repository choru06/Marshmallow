// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const frame = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/standalone/SwitcherCandyFrame.js'), 'utf8')
    .replace(/^\.pragma library\s*$/m, ''), frame);

test('window frame preserves observed aspect ratio and leaves room for its icon', () => {
    let shown = 0;
    for (const slot of [0, 24, 40, 48, 56, 64, 72]) {
        for (const width of [0, 48, 84, 120, 144, 200]) {
            for (const [w,h] of [[1920,1080],[1080,1920],[800,800],[3440,1440],[200,2000],[2000,200]]) {
                const p = frame.pose(width, slot, {width:w,height:h});
                if (!p) continue;
                shown++;
                assert.ok(p.width <= width && p.height + 3 <= slot);
                assert.ok(Math.abs(p.width/p.height - w/h) < 1e-9);
                assert.ok(p.icon >= 22 && p.icon <= 42);
                assert.ok(p.icon + 8 <= p.width + 1e-9);
                assert.ok(p.icon + 12 <= p.height + 1e-9);
            }
        }
    }
    assert.ok(shown > 0);
    const landscape = frame.pose(144,72,{width:1920,height:1080});
    const portrait = frame.pose(144,72,{width:1080,height:1920});
    assert.ok(landscape && portrait && landscape.width > landscape.height && portrait.width < portrait.height);
    assert.ok(frame.pose(144,72,{width:800,height:800}));
});

test('unknown geometry and tiny or pathological ratios preserve the original icon', () => {
    for (const g of [null, {}, {width:0,height:100}, {width:-1,height:100}, {width:NaN,height:100},
        {width:100,height:Infinity}, {width:'100',height:100}, {width:1,height:1e6}])
        assert.equal(frame.pose(144,72,g), null);
    for (const [width,slot] of [[0,72],[144,0],[144,24],[NaN,72],[144,Infinity]])
        assert.equal(frame.pose(width,slot,{width:800,height:800}), null);
});
