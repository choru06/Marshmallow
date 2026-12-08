// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const {test} = require('node:test');
const schema = require('./qml_js_loader')('SettingsSchema.js');
const plain = value => Array.from(value);

function favoriteReference(values) {
    return Array.isArray(values) ? values.filter((id, index) =>
        typeof id === 'string' && id.length <= 80 && id.trim() === id
        && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id) && values.indexOf(id) === index).slice(0, 32) : [];
}

function uniqueReference(values, allowed) {
    return values.filter((value, index) => typeof value === 'string'
        && allowed.indexOf(value) >= 0 && values.indexOf(value) === index);
}

function appendUnreadableTail(values) {
    Object.defineProperty(values, values.length, {get() {
        assert.fail('inspected an entry after the retained selection was complete');
    }});
    return values;
}

test('theme favorites stop after the first 32 distinct valid IDs', () => {
    const expected = Array.from({length: 32}, (_, i) => 'theme-' + i);
    const input = appendUnreadableTail(['bad id', null, ...expected.flatMap(id => [id, id])]);
    assert.deepEqual(plain(schema.favoriteIds(input)), expected);
});

test('whitelisted selections stop when every permitted ID is retained', () => {
    const allowed = ['clock', 'memo', 'weather'];
    const input = appendUnreadableTail(['bad', 'memo', 'memo', {}, 'clock', 'weather']);
    assert.deepEqual(plain(schema.unique(input, allowed)), ['memo', 'clock', 'weather']);
});

test('effect layer selection stops at its two-item limit', () => {
    const allowed = ['prism', 'aurora', 'sugar', 'bubbles', 'stitches', 'foil'];
    const input = appendUnreadableTail(['bad', 'sugar', 'sugar', 'aurora']);
    assert.deepEqual(plain(schema.unique(input, allowed, 2)), ['sugar', 'aurora']);
});

test('bounded selection preserves the previous filtering and ordering rules', () => {
    let seed = 51;
    function rand(n) { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed % n; }
    const allowed = ['clock', 'memo', 'weather', '__proto__', 'constructor'];
    const pool = [...allowed, null, 0, {}, 'bad\n', ' bad', '', 'UPPER', 'a'.repeat(81),
        ...Array.from({length: 65}, (_, i) => 'theme-' + i)];
    for (let trial = 0; trial < 500; trial++) {
        const input = new Array(rand(180));
        for (let i = 0; i < input.length; i++) if (rand(5)) input[i] = pool[rand(pool.length)];
        assert.deepEqual(plain(schema.favoriteIds(input)), favoriteReference(input));
        assert.deepEqual(plain(schema.unique(input, allowed)), uniqueReference(input, allowed));
        assert.deepEqual(plain(schema.unique(input, allowed, 2)), uniqueReference(input, allowed).slice(0, 2));
    }
    for (const invalid of [null, undefined, {}, 'clock']) assert.deepEqual(plain(schema.favoriteIds(invalid)), []);
    assert.deepEqual(plain(schema.unique(['memo', 'clock'], [])), []);
});
