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
        insert: (index, row) => rows.splice(index, 0, ...(Array.isArray(row) ? row : [row]).map(item => Object.assign({}, item))),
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


test('contiguous removals use one model call per run and keep surviving identities', () => {
    const original = Array.from({length: 100}, (_, i) => ({key: String(i)}));
    const rows = original.slice(), calls = [];
    const model = {
        get count() { return rows.length; },
        get: index => rows[index],
        remove: (index, count) => { calls.push([index, count]); rows.splice(index, count); },
        move: (from, to, count) => rows.splice(to, 0, ...rows.splice(from, count)),
        insert: (index, row) => rows.splice(index, 0, row),
        setProperty: (index, name, value) => { rows[index][name] = value; }
    };
    sync.syncKeyed(model, 'key', ['80', '20', 'new', '21'], {'20': {label: 'updated'}});
    assert.deepEqual(calls, [[81, 19], [22, 58], [0, 20]]);
    assert.deepEqual(rows.map(row => row.key), ['80', '20', 'new', '21']);
    assert.equal(rows[0], original[80]);
    assert.equal(rows[1], original[20]);
    assert.equal(rows[3], original[21]);
    assert.equal(rows[1].label, 'updated');
    calls.length = 0;
    sync.syncKeyed(model, 'key', []);
    assert.deepEqual(calls, [[0, 4]]);
    assert.equal(rows.length, 0);
});

test('duplicate existing keys recover to unique rows while retaining first delegates', () => {
    const cases = [[]];
    for (let n = 1; n <= 5; ++n)
        for (const prefix of cases.filter(row => row.length === n - 1))
            for (const key of ['a', 'b', 'c']) cases.push(prefix.concat(key));
    for (const current of cases) for (const next of sequences(['a','b','c','new'])) {
        const original = current.map(key => ({key}));
        const rows = original.slice();
        for (const step of sync.keyedPatch(current, next)) {
            if (step.op === 'remove') rows.splice(step.index, 1);
            else if (step.op === 'move') rows.splice(step.to, 0, rows.splice(step.from, 1)[0]);
            else rows.splice(step.index, 0, {key: step.key});
        }
        assert.deepEqual(rows.map(row => row.key), next);
        for (const key of next) if (current.includes(key))
            assert.equal(rows.find(row => row.key === key), original[current.indexOf(key)]);
    }
});

test('contiguous insertions use one model call per run and preserve surviving rows', () => {
    const rows = [], calls = [];
    const model = {
        get count() { return rows.length; },
        get: index => rows[index],
        remove: (index, count) => rows.splice(index, count),
        move: (from, to, count) => rows.splice(to, 0, ...rows.splice(from, count)),
        insert: (index, value) => {
            const items = Array.isArray(value) ? value : [value];
            calls.push([index, items.length]);
            rows.splice(index, 0, ...items.map(row => Object.assign({}, row)));
        },
        setProperty: (index, name, value) => { rows[index][name] = value; }
    };
    sync.syncKeyed(model, 'key', ['a', 'b', 'c', 'a'], {b: {label: 'B'}});
    assert.deepEqual(calls, [[0, 3]]);
    assert.deepEqual(rows.map(row => row.key), ['a', 'b', 'c']);
    const [a, b, c] = rows;
    calls.length = 0;
    sync.syncKeyed(model, 'key', ['x', 'y', 'c', 'm', 'n', 'a', 'b', 'z', 'w'],
        {x: {label: 'X'}, b: {label: 'Updated'}, w: {label: 'W'}});
    assert.equal(calls.length, 3);
    assert.deepEqual(calls.map(call => call[1]), [2, 2, 2]);
    assert.deepEqual(rows.map(row => row.key), ['x', 'y', 'c', 'm', 'n', 'a', 'b', 'z', 'w']);
    assert.equal(rows[2], c);
    assert.equal(rows[5], a);
    assert.equal(rows[6], b);
    assert.equal(rows[0].label, 'X');
    assert.equal(b.label, 'Updated');
    assert.equal(rows[8].label, 'W');
    calls.length = 0;
    sync.syncKeyed(model, 'key', rows.map(row => row.key));
    assert.deepEqual(calls, []);
});

test('a long ordered insertion run needs no array anchor lookup', () => {
    const measured = vm.createContext({});
    vm.runInContext(code.replace(/^\.pragma library\s*/, ''), measured);
    vm.runInContext(`var searches = 0;
        const originalIndexOf = Array.prototype.indexOf;
        Array.prototype.indexOf = function (...args) {
            ++searches;
            return originalIndexOf.apply(this, args);
        };`, measured);
    const added = Array.from({length: 4096}, (_, i) => `new-${i}`);
    const steps = measured.keyedPatch(['left', 'right'], ['left', ...added, 'right']);
    assert.equal(steps.length, added.length);
    assert.ok(steps.every(step => step.op === 'insert' && step.index === 1));
    assert.equal(measured.searches, 0);
});

test('dense reorders preserve first delegates and avoid repeated array position searches', () => {
    const measured = vm.createContext({});
    vm.runInContext(code.replace(/^\.pragma library\s*/, ''), measured);
    vm.runInContext(`var searches=0;
        const originalIndexOf=Array.prototype.indexOf;
        Array.prototype.indexOf=function(...args){searches++;return originalIndexOf.apply(this,args);};`, measured);
    const keys=Array.from({length:5000},(_,i)=>String(i));
    const current=keys.slice();
    current.splice(300,0,'100');
    const next=keys.filter((_,i)=>i%13!==0).reverse();
    next.splice(100,0,'new-a','new-b');
    next.push(next[0]);
    const original=current.map(key=>({key}));
    const rows=original.slice();
    let moves=0;
    for(const step of measured.keyedPatch(current,next)){
        if(step.op==='remove')rows.splice(step.index,1);
        else if(step.op==='move'){moves++;rows.splice(step.to,0,rows.splice(step.from,1)[0]);}
        else rows.splice(step.index,0,{key:step.key});
    }
    const wanted=Array.from(new Set(next));
    assert.deepEqual(rows.map(r=>r.key),wanted);
    const first=new Map();
    for(const r of original)if(!first.has(r.key))first.set(r.key,r);
    for(const r of rows)if(first.has(r.key))assert.equal(r,first.get(r.key));
    assert.equal(moves,keys.filter((_,i)=>i%13!==0).length-1);
    assert.equal(measured.searches,0);
});

test('visible object reconciliation keeps identity and never reuses a retired key', () => {
    const a = {id:'same'}, b = {id:'same'}, c = {id:'other'};
    let p = sync.identityRecords([], [a,b,a,null,c], 0);
    assert.deepEqual(Array.from(p.records, r=>r.key), ['1','2','3']);
    const first=p.records[0], second=p.records[1], third=p.records[2];
    p=sync.identityRecords(p.records,[c,a,b,c],p.nextKey);
    assert.equal(p.records[0],third);
    assert.equal(p.records[1],first);
    assert.equal(p.records[2],second);
    assert.equal(p.nextKey,3);
    p=sync.identityRecords(p.records,[b],p.nextKey);
    assert.equal(p.records[0],second);
    p=sync.identityRecords(p.records,[a,b,{id:'same'}],p.nextKey);
    assert.deepEqual(Array.from(p.records,r=>r.key),['4','2','5']);
    assert.equal(p.records[1],second);
    assert.notEqual(p.records[0],first);
    assert.equal(p.nextKey,5);
});

test('identity reconciliation remains correct across large reordered and duplicated lists', () => {
    const items=Array.from({length:10000},(_,i)=>({id:String(i%10)}));
    const first=sync.identityRecords([],items,0);
    const next=items.filter((_,i)=>i%3!==0).reverse();
    const plan=sync.identityRecords(first.records,next.concat(next),first.nextKey);
    assert.equal(plan.records.length,next.length);
    assert.equal(plan.nextKey,first.nextKey);
    const reference=new Map(first.records.map(record=>[record.item,record]));
    for(let i=0;i<next.length;i++) assert.equal(plan.records[i],reference.get(next[i]));
});


test('many separated insertions with one move use the rank index', () => {
    const measured = vm.createContext({});
    const arrayOnly = vm.createContext({});
    vm.runInContext(code.replace(/^\.pragma library\s*/, ''), measured);
    vm.runInContext(code.replace(/^\.pragma library\s*/, '')
        .replace('rows.length >= 4096 && (rows.length - stationary.size >= 2048 || insertionRuns >= 2048)', 'false'), arrayOnly);
    vm.runInContext(`var searches = 0;
        const originalIndexOf = Array.prototype.indexOf;
        Array.prototype.indexOf = function (...args) {
            ++searches;
            return originalIndexOf.apply(this, args);
        };`, measured);
    const keys = Array.from({length: 4096}, (_, i) => String(i));
    const rotated = keys.slice(1).concat(keys[0]);
    const mixed = rotated.flatMap((key, i) => [key, 'new-' + i]);
    const steps = measured.keyedPatch(keys, mixed);
    assert.equal(JSON.stringify(steps), JSON.stringify(arrayOnly.keyedPatch(keys, mixed)));
    assert.equal(measured.searches, 0);
    assert.equal(steps.filter(step => step.op === 'move').length, 1);
    const rows = keys.map(key => ({key})), retained = new Map(rows.map(row => [row.key, row]));
    for (const step of steps) {
        if (step.op === 'move') rows.splice(step.to, 0, rows.splice(step.from, 1)[0]);
        else if (step.op === 'insert') rows.splice(step.index, 0, {key: step.key});
        else rows.splice(step.index, 1);
    }
    assert.deepEqual(rows.map(row => row.key), mixed);
    for (const row of rows) if (retained.has(row.key)) assert.equal(row, retained.get(row.key));

    measured.searches = 0;
    const singleRun = rotated.slice(0, 2048).concat(
        Array.from({length: 4096}, (_, i) => 'new-' + i), rotated.slice(2048));
    const single = measured.keyedPatch(keys, singleRun);
    assert.equal(JSON.stringify(single), JSON.stringify(arrayOnly.keyedPatch(keys, singleRun)));
    assert.ok(measured.searches > 0 && measured.searches <= 3);
});
