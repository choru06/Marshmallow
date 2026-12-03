// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const format = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/Format.js'), 'utf8')
    .replace(/^\.pragma library\s*/, ''), format);

// C34: one copy of the clock and seek-step helpers.
test('countdowns round up and elapsed time rounds down', () => {
    assert.equal(format.countdown(59.2), '01:00');
    assert.equal(format.countdown(0.1), '00:01', 'a running timer never shows 00:00');
    assert.equal(format.countdown(3725), '1:02:05');
    assert.equal(format.elapsed(59.9), '00:59');
    assert.equal(format.elapsed(3600), '1:00:00');
    for (const bad of [NaN, -5, undefined, Infinity, '12'])
        assert.equal(format.countdown(bad), '00:00');
});

test('the seek step follows the setting within 5 to 60 seconds', () => {
    assert.equal(format.seekStep({mediaSeekStep: 15}), 15);
    assert.equal(format.seekStep({mediaSeekStep: 2}), 5);
    assert.equal(format.seekStep({mediaSeekStep: 600}), 60);
    assert.equal(format.seekStep({}), 10);
    assert.equal(format.seekStep(null), 10);
});
