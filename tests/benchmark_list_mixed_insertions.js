// SPDX-License-Identifier: MIT
// node tests/benchmark_list_mixed_insertions.js /tmp/ListSync-baseline.js
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const {performance} = require('node:perf_hooks');
const load = s => new Function(s.replace(/^\.pragma library\s*/, '') + '\nreturn keyedPatch;')();
const baseline = load(fs.readFileSync(process.argv[2], 'utf8'));
const candidate = load(fs.readFileSync(path.join(__dirname, '../companion-shell/ListSync.js'), 'utf8'));
const quantiles = values => {
    const v = values.slice().sort((a, b) => a - b);
    return Object.fromEntries([.5, .95, .99].map(q => ['p' + Math.round(100 * q), v[Math.ceil(v.length*q)-1]]));
};
const results = [];
let sink = 0;
for (const n of [128, 4096, 8192]) {
    const current = Array.from({length:n}, (_, i) => 'k' + i);
    const rotated = current.slice(1).concat(current[0]);
    const fixtures = [
        ['interleaved', rotated.flatMap((k,i) => [k, 'new'+i])],
        ['single-run', rotated.slice(0,n/2).concat(Array.from({length:n},(_,i)=>'new'+i), rotated.slice(n/2))],
        ['one-move', rotated], ['reverse', current.slice().reverse()]
    ];
    for (const [mode, wanted] of fixtures) {
        assert.equal(JSON.stringify(baseline(current,wanted)), JSON.stringify(candidate(current,wanted)));
        const reps = n === 128 ? 100 : n === 4096 ? 3 : 1;
        const raw = {baseline:[],candidate:[]};
        for (let i=-4;i<101;i++) {
            for (const key of i%2===0?['baseline','candidate']:['candidate','baseline']) {
                const fn = key==='baseline'?baseline:candidate;
                const start = performance.now();
                for(let j=0;j<reps;j++) sink += fn(current,wanted).length;
                if(i>=0) raw[key].push((performance.now()-start)/reps);
            }
        }
        results.push({n,mode,reps,raw,summary:{baseline:quantiles(raw.baseline),candidate:quantiles(raw.candidate)}});
    }
}
console.log(JSON.stringify({node:process.version,units:'ms per plan (batch mean)',samples:101,sink,results},null,2));
