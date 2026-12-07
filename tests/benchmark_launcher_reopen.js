// SPDX-License-Identifier: MIT
// Synthetic JS-only comparison of drawer model preparation, not Qt/Wayland latency.
const assert = require("node:assert/strict");
const { performance } = require("node:perf_hooks");
const {buildIndex, createRanker, createCatalogAccess} = require("./qml_js_loader")("LauncherLogic.js");
const apps = Array.from({length: 5000}, (_, i) => ({
    id: "org.example.app" + i, name: "Application " + i, categories: ["Utility"]
}));
const index = buildIndex(apps);
const rank = createRanker(index);
const recentIds = apps.slice(0, 8).map(app => app.id);
const ranking = rank("", "");
function baseline() {
    const lookup = Object.create(null);
    for (const record of index) lookup[record.entry.id] = record.entry;
    return [recentIds.map(id => lookup[id]).filter(Boolean), ranking.map(row => row.entry)];
}
const access = createCatalogAccess(index);
function candidate() {
    return [access.recentEntries(recentIds), access.entriesFor(ranking)];
}
assert.deepEqual(candidate(), baseline());
const opens = 1000;
function measure(fn) {
    const start = performance.now();
    let count = 0;
    for (let i = 0; i < opens; i++) {
        const result = fn();
        count += result[0].length + result[1].length;
    }
    return {ms: performance.now() - start, count};
}
const before = [], after = [];
for (let i = 0; i < 9; i++) {
    const order = i % 2 ? [[candidate, after], [baseline, before]] : [[baseline, before], [candidate, after]];
    for (const [fn, target] of order) target.push(measure(fn));
}
assert.ok(before.concat(after).every(sample => sample.count === opens * (apps.length + recentIds.length)));
const median = samples => samples.map(s => s.ms).sort((a, b) => a - b)[Math.floor(samples.length / 2)];
console.log(JSON.stringify({apps: apps.length, opens, baselineMs: median(before),
    candidateMs: median(after), speedup: median(before) / median(after), before, after}, null, 2));
