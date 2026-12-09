// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../companion-shell/ListSync.js'), 'utf8')
    .replace(/^\.pragma library\s*/, '');
function load() {
    let maps = 0;
    class CountingMap extends Map {
        constructor(...args) { super(...args); ++maps; }
    }
    const context = vm.createContext({Map: CountingMap});
    vm.runInContext(source, context);
    return {context, count: () => maps};
}
function plain(steps) { return JSON.parse(JSON.stringify(steps)); }

test('unchanged unique keys do not allocate a position or survivor map', () => {
    const {context, count} = load();
    const keys = Array.from({length:1024}, (_,i) => String(i));
    assert.equal(context.keyedPatch(keys, keys).length, 0);
    assert.equal(count(), 0);
});
test('ordered mixed edits need only the survivor map and retain exact indices', () => {
    const {context, count} = load();
    const steps = context.keyedPatch(['a','a','b','c','d'], ['x','a','y','c','z','z']);
    assert.deepEqual(plain(steps), [
        {op:'remove',index:4}, {op:'remove',index:2}, {op:'remove',index:1},
        {op:'insert',index:2,key:'z'}, {op:'insert',index:1,key:'y'}, {op:'insert',index:0,key:'x'}
    ]);
    assert.equal(count(), 1);
});
test('interleaved ordered additions retain every surviving delegate', () => {
    const {context} = load();
    const old = Array.from({length:5000}, (_,i) => ({key:String(i)}));
    const rows = old.slice();
    const keys = old.flatMap((row,i) => i%2 ? [] : [row.key,'new'+i]);
    const model = {
        get count() { return rows.length; },
        get: i => rows[i],
        remove: (i,n) => rows.splice(i,n),
        move: () => assert.fail('order-preserving edits cannot move rows'),
        insert: (i,row) => rows.splice(i,0,...(Array.isArray(row)?row:[row])),
        setProperty: (i,k,v) => {rows[i][k]=v;}
    };
    const values = Object.fromEntries(keys.map(key => [key,{active:true}]));
    context.syncKeyed(model,'key',keys,values);
    assert.deepEqual(rows.map(r=>r.key),keys);
    assert.ok(rows.every(r=>r.active));
    for(let i=0;i<old.length;i+=2) assert.equal(rows[i],old[i]);
});
