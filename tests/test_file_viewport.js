const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const {thumbnailRange} = load(path.join(__dirname, '../apps/native/qml/FileViewport.js'));
const range = (...args) => Array.from(thumbnailRange(...args));

test('settled bottom includes final row despite stale or shifted origin', () => {
    assert.deepEqual(range(120, 560, 300, 140, 150, 3900, 150, false, true), [112, 120]);
    assert.deepEqual(range(119, 560, 220, 140, 150, 4000, 150, false, true), [112, 119]);
});

test('settled top ignores transient origin and fits short models', () => {
    assert.deepEqual(range(120, 560, 300, 140, 150, 450, 0, true, false), [0, 8]);
    assert.deepEqual(range(3, 560, 300, 140, 150, 450, 0, true, true), [0, 3]);
});

test('interior respects origin and includes partly visible rows', () => {
    assert.deepEqual(range(120, 560, 220, 140, 150, 700, 125, false, false), [12, 24]);
    assert.deepEqual(range(120, 560, 300, 140, 150, 425, 125, false, false), [8, 16]);
});

test('bounds overscroll and recalculates changed column counts', () => {
    assert.deepEqual(range(120, 560, 220, 140, 150, 9999, 0, false, false), [112, 120]);
    assert.deepEqual(range(119, 420, 300, 140, 150, -50, 0, false, false), [0, 6]);
    assert.deepEqual(range(119, 420, 300, 140, 150, 4000, 0, false, true), [114, 119]);
});

test('invalid or empty viewport never requests items', () => {
    for (const args of [[0, 560, 300, 140, 150, 0, 0, true, true],
                        [120, 0, 300, 140, 150, 0, 0, true, false],
                        [120, 560, 300, NaN, 150, 0, 0, false, false],
                        [120, 560, 300, 140, 150, Infinity, 0, false, false]])
        assert.deepEqual(range(...args), [0, 0]);
});
