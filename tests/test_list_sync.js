// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const sync = vm.createContext({});
const code = fs.readFileSync(path.join(__dirname, '../companion-shell/ListSync.js'), 'utf8');
vm.runInContext(code.replace(/^\.pragma library\s*/, ''), sync);
test('keyed patches keep surviving rows and reach the requested order', () => {
    const apply = (rows, next) => {
        const result = rows.slice();
        for (const step of sync.keyedPatch(rows, next)) {
            if (step.op === 'remove') result.splice(step.index, 1);
            else if (step.op === 'move') result.splice(step.to, 0, result.splice(step.from, 1)[0]);
            else result.splice(step.index, 0, step.key);
        }
        return result;
    };
    assert.deepEqual(Array.from(sync.keyedPatch(['a', 'b'], ['c', 'a', 'b'])).map(step => step.op), ['insert']);
    assert.deepEqual(Array.from(sync.keyedPatch(['a', 'b', 'c'], ['a', 'c'])).map(step => step.op), ['remove']);
    assert.equal(sync.keyedPatch(['a', 'b'], ['a', 'b']).length, 0);
    const cases = [[[], ['x', 'y']], [['a', 'b', 'c'], ['c', 'b', 'a']], [['a', 'b', 'c', 'd'], ['e', 'd', 'b']],
                   [['a', 'b'], ['b', 'b', 'a']], [['a'], []]];
    for (const [rows, next] of cases)
        assert.deepEqual(apply(rows, next), Array.from(new Set(next)));
});

test('a synced model keeps surviving rows and updates their other roles in place', () => {
    const rows = [];
    const model = {
        get count() { return rows.length; },
        get: index => rows[index],
        remove: (index, count) => rows.splice(index, count),
        move: (from, to, count) => rows.splice(to, 0, ...rows.splice(from, count)),
        insert: (index, row) => rows.splice(index, 0, Object.assign({}, row)),
        setProperty: (index, name, value) => { rows[index][name] = value; },
    };
    sync.syncKeyed(model, 'key', ['a', 'b'], {a: {running: ''}, b: {running: 'b'}});
    const kept = rows[1];
    sync.syncKeyed(model, 'key', ['c', 'b'], {b: {running: ''}, c: {running: 'c'}});
    assert.deepEqual(rows.map(row => row.key), ['c', 'b']);
    assert.equal(rows[1], kept, 'the surviving row is the same object');
    assert.equal(kept.running, '');
    assert.equal(rows[0].running, 'c');
});

test('moving one row across a long list needs only one model move', () => {
    const keys = Array.from({length: 40}, (_, index) => String(index));
    for (const next of [keys.slice(1).concat(keys[0]), [keys[39]].concat(keys.slice(0, -1))]) {
        const steps = sync.keyedPatch(keys, next);
        assert.equal(steps.length, 1);
        assert.equal(steps[0].op, 'move');
    }
});

// Independent quadratic LCS oracle: every surviving key outside a longest
// common subsequence must move at least once (single-row model.move).
function commonLength(a, b) {
    const lengths = Array.from({length: a.length + 1}, () => Array(b.length + 1).fill(0));
    for (let i = 0; i < a.length; ++i)
        for (let j = 0; j < b.length; ++j)
            lengths[i + 1][j + 1] = a[i] === b[j] ? lengths[i][j] + 1
                : Math.max(lengths[i][j + 1], lengths[i + 1][j]);
    return lengths[a.length][b.length];
}

function sequences(keys) {
    return [[]].concat(keys.flatMap(key => sequences(keys.filter(other => other !== key))
        .map(rest => [key].concat(rest))));
}

test('all ordered subsets of four keys use minimal moves and preserve row identity', () => {
    const cases = sequences(['a', 'b', 'c', '한글']);
    for (const current of cases) for (const next of cases) {
        const original = current.map(key => ({key}));
        const rows = original.slice();
        const counts = {remove: 0, insert: 0, move: 0};
        for (const step of sync.keyedPatch(current, next)) {
            ++counts[step.op];
            if (step.op === 'remove') {
                assert.ok(step.index >= 0 && step.index < rows.length);
                assert.ok(!next.includes(rows[step.index].key));
                rows.splice(step.index, 1);
            } else if (step.op === 'insert') {
                assert.ok(step.index >= 0 && step.index <= rows.length);
                assert.ok(!current.includes(step.key));
                rows.splice(step.index, 0, {key: step.key});
            } else {
                assert.equal(step.op, 'move');
                assert.ok(step.from >= 0 && step.from < rows.length);
                assert.ok(step.to >= 0 && step.to < rows.length && step.to !== step.from);
                rows.splice(step.to, 0, rows.splice(step.from, 1)[0]);
            }
        }
        assert.deepEqual(rows.map(row => row.key), next);
        for (const row of original) if (next.includes(row.key))
            assert.equal(rows.find(other => other.key === row.key), row);
        const surviving = current.filter(key => next.includes(key)).length;
        assert.deepEqual(counts, {remove: current.length - surviving, insert: next.length - surviving,
            move: surviving - commonLength(current, next)}, JSON.stringify({current, next}));
    }
});

test('sparse edits do not search the entire list once per stationary row', () => {
    // Count index searches rather than assert wall-clock timings on CI.
    const measured = vm.createContext({});
    vm.runInContext(code.replace(/^\.pragma library\s*/, ''), measured);
    vm.runInContext(`var searches = 0;
        const originalIndexOf = Array.prototype.indexOf;
        Array.prototype.indexOf = function (...args) {
            ++searches;
            return originalIndexOf.apply(this, args);
        };`, measured);
    const keys = Array.from({length: 4096}, (_, i) => String(i));
    for (const next of [keys.slice(1).concat(keys[0]),
        [keys[keys.length - 1]].concat(keys.slice(0, -1)),
        keys.slice(0, 2048).concat('new', keys.slice(2048))]) {
        measured.searches = 0;
        assert.equal(measured.keyedPatch(keys, next).length, 1);
        assert.ok(measured.searches <= 2, `unexpected index searches: ${measured.searches}`);
    }
});


test('cold load and append-only updates insert at final tail positions', () => {
    const keys = Array.from({length: 5000}, (_, i) => String(i));
    for (const prefix of [0, 1, 2500, 4999, 5000]) {
        const steps = sync.keyedPatch(keys.slice(0, prefix), keys);
        assert.equal(steps.length, keys.length - prefix);
        for (let i = 0; i < steps.length; ++i) {
            assert.equal(steps[i].op, 'insert');
            assert.equal(steps[i].index, prefix + i);
            assert.equal(steps[i].key, keys[prefix + i]);
        }
    }
    const steps = Array.from(sync.keyedPatch(['a', 'obsolete', 'b'], ['a', 'b', 'c', 'c', 'd']));
    assert.deepEqual(steps.map(s => [s.op, s.index, s.key]),
        [['remove', 1, undefined], ['insert', 2, 'c'], ['insert', 3, 'd']]);
});


test('interleaved insertions preserve backwards edit order and surviving rows', () => {
    const current = ['a', 'obsolete', 'c', 'e'];
    const next = ['x', 'a', 'b', 'c', 'd', 'e', 'z', 'b'];
    const steps = Array.from(sync.keyedPatch(current, next));
    assert.deepEqual(steps.map(s => [s.op, s.index, s.key]),
        [['remove', 1, undefined], ['insert', 3, 'z'], ['insert', 2, 'd'],
         ['insert', 1, 'b'], ['insert', 0, 'x']]);
    const keys = Array.from({length: 5000}, (_, i) => String(i));
    const original = keys.filter((_, i) => i % 2 === 0).map(key => ({key}));
    const rows = original.slice();
    for (const step of sync.keyedPatch(rows.map(row => row.key), keys)) {
        assert.equal(step.op, 'insert');
        rows.splice(step.index, 0, {key: step.key});
    }
    assert.deepEqual(rows.map(row => row.key), keys);
    for (let i = 0; i < original.length; ++i)
        assert.equal(rows[2 * i], original[i]);
});

test('large ordered removals and replacements need no moves', () => {
    const current = Array.from({length: 5000}, (_, i) => String(i));
    const next = current.map((key, i) => i % 2 ? key : 'new-' + i);
    const steps = Array.from(sync.keyedPatch(current, next));
    assert.equal(steps.length, 5000);
    const rows = current.slice();
    for (let i = 0; i < steps.length; ++i) {
        const step = steps[i];
        if (i < 2500) {
            assert.equal(step.op, 'remove');
            assert.equal(step.index, 4998 - 2 * i);
            rows.splice(step.index, 1);
        } else {
            assert.equal(step.op, 'insert');
            rows.splice(step.index, 0, step.key);
        }
    }
    assert.deepEqual(rows, next);
});
