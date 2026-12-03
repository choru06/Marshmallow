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
