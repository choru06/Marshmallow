// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const {test} = require('node:test');
const load = require('./qml_js_loader');
const {equal} = load('JsonValueEqual.js');
const schema = load('SettingsSchema.js');
const catalog = load('ThemeCatalog.js');

// Previous implementation: compare only own enumerable keys, not prototypes.
function reference(a, b) {
    if (a === b) return true;
    if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
    var keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every(function (key) {
        return Object.prototype.hasOwnProperty.call(b, key) && reference(a[key], b[key]);
    });
}
function check(a,b) {
    const expected = reference(a,b);
    for (const compare of [equal, schema.sameValue, catalog.sameValue]) assert.equal(compare(a,b),expected);
}
test('strict primitives and cross-realm JSON', () => {
    for (const a of [null, undefined, NaN, Infinity, 0, -0, 1, '1', true, false, '', [], {}, {a:1}]) {
        for (const b of [null, undefined, NaN, Infinity, 0, -0, 1, '1', true, false, '', [], {}, {a:1}]) check(a,b);
    }
    check(JSON.parse('{"a":[1,{"b":2}]}'), JSON.parse('{"a":[1,{"b":2}]}'));
});
test('own keys, sparse arrays, prototype names, no conversion method calls', () => {
    const poison = () => { assert.fail('must not call conversion methods'); };
    const a = {constructor: 1, valueOf:poison, toString:poison, hasOwnProperty:poison};
    check(a,{...a});
    check(JSON.parse('{"__proto__":1}'), JSON.parse('{"__proto__":2}'));
    check(Object.assign(Object.create(null), {x:1}),{x:1});
    check({x:1},Object.create({x:1}));
    check([,],[]); check([undefined], [,]);
    const x=[1], y=[1]; x.meta=2;y.meta=3;check(x,y);
    check({a:1,b:2},{b:2,a:1});
});
test('seeded nested configuration pairs', () => {
    let seed=12345;
    function next(n) { seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed%n; }
    function value(depth) {
        const kind=next(depth?6:4);
        if(kind<4) return [null,!!next(2),next(100),'설정'+next(10)][kind];
        if(kind===4) return Array.from({length:next(5)},()=>value(depth-1));
        return Object.fromEntries(Array.from({length:next(5)},(_,i)=>['k'+i,value(depth-1)]));
    }
    for(let i=0;i<4000;i++) {const a=value(4), b=i%2?JSON.parse(JSON.stringify(a)):value(4);check(a,b);}
});
