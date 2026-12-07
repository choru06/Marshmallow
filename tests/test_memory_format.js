const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const { memoryBytes } = load(path.join(__dirname, '../apps/native/qml/MemoryFormat.js'));

test('memory formatting uses binary units without hiding small nonzero values', () => {
    for (const [value, expected] of [
        [0, '0 B'], [1, '1 B'], [1023, '1023 B'], [1024, '1.0 KiB'],
        [4096, '4.0 KiB'], [1536, '1.5 KiB'], [2**20, '1.0 MiB'],
        [2**29, '512.0 MiB'], [2**30, '1.0 GiB'], [3*2**29, '1.5 GiB'],
        [2**40, '1.0 TiB'], [2**50, '1.0 PiB'],
        [Number.MAX_SAFE_INTEGER, '8.0 PiB']
    ]) assert.equal(memoryBytes(value), expected);
});

test('rounding does not leave a 1024.0 label in the lower unit', () => {
    for (const [value, expected] of [
        [1048524, '1023.9 KiB'], [1048525, '1.0 MiB'],
        [2**30 - 52429, '1023.9 MiB'], [2**30 - 52428, '1.0 GiB']
    ]) assert.equal(memoryBytes(value), expected);
});

test('unknown, invalid or unsafe measurements are not zero bytes', () => {
    for (const value of [undefined, null, NaN, Infinity, -Infinity, -1, 0.5,
        '4096', true, {}, Number.MAX_SAFE_INTEGER + 1])
        assert.equal(memoryBytes(value), '');
});
