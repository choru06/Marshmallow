const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const { cpuFraction, memoryFraction } = load(path.join(__dirname, '../apps/native/qml/ProcessUsage.js'));

test('CPU track distinguishes zero, unknown and multiple logical cores', () => {
    for (const [value, expected] of [[0,0],[0.1,0.001],[25,0.25],[100,1],[250,1],
        [null,-1],[undefined,-1],[-1,-1],[NaN,-1],[Infinity,-1],['50',-1]])
        assert.equal(cpuFraction(value), expected, String(value));
});

test('RSS track uses physical RAM and rejects missing or invalid denominators', () => {
    for (const [rss,total,expected] of [[0,1024,0],[256,1024,0.25],[1024,1024,1],
        [2048,1024,1],[1,0,-1],[1,null,-1],[0,undefined,-1],[-1,1024,-1],
        [NaN,1024,-1],[1,Infinity,-1],['1',1024,-1],[1,1.5,-1],
        [Number.MAX_SAFE_INTEGER+1,1024,-1],[1,Number.MAX_SAFE_INTEGER+1,-1]])
        assert.equal(memoryFraction(rss,total), expected, String([rss,total]));
});
