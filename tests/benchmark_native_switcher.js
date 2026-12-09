// SPDX-License-Identifier: MIT
// Measures only MRU ordering and workspace label preparation (not QML or GPU).
const assert = require("node:assert/strict");
const {performance} = require("node:perf_hooks");
const load = require("./qml_js_loader.js");
const layout = load("standalone/SwitcherLayout.js");

// Reference: main 8c1df618 NativeSwitcher.orderedRows and
// StandaloneLogic.workspaceLabel, restricted to ID + workspace label.
function baseline(rows, recent, workspaces) {
    const ranks = new Map();
    for (let i = 0; i < recent.length; ++i)
        if (!ranks.has(recent[i])) ranks.set(recent[i], i);
    const rank = id => ranks.has(String(id)) ? ranks.get(String(id)) : recent.length;
    return rows.map((row, index) => ({row, index}))
        .sort((a, b) => rank(a.row.id) - rank(b.row.id) || a.index - b.index)
        .map(({row}) => {
            const ws = workspaces.find(ws => ws.id === row.workspaceRef);
            return [row.id, ws ? (ws.name || String(ws.index)) : ""];
        });
}
function candidate(rows, recent, workspaces) {
    const labels = layout.workspaceLabels(workspaces);
    return Array.from(layout.orderedWindows(rows, recent),
        row => [row.id, labels.get(row.workspaceRef) || ""]);
}
function summarize(samples) {
    const sorted = samples.slice().sort((a,b) => a-b);
    const rank = p => sorted[Math.ceil(p*sorted.length)-1];
    return {p50:rank(0.5),p95:rank(0.95),p99:rank(0.99),samples};
}
const results = [];
for (const [n, w] of [[10, 4], [100, 10], [1000, 1000]]) {
    const workspaces = Array.from({length:w}, (_,i) => ({id:"ws"+i,name:i%3?"name"+i:"",index:i+1}));
    const rows = Array.from({length:n}, (_,i) => ({id:"w"+i,appId:"app",workspaceRef:"ws"+((i*37)%w)}));
    const recent = rows.filter((_,i) => i%2===0).reverse().map(row => row.id);
    assert.deepEqual(candidate(rows,recent,workspaces),baseline(rows,recent,workspaces));
    const operations = {baseline, candidate}, samples = {baseline:[],candidate:[]};
    for (let i=0;i<6;i++) for (const fn of Object.values(operations)) fn(rows,recent,workspaces);
    for (let i=0;i<31;i++) {
        for (const key of i%2?["candidate","baseline"]:["baseline","candidate"]) {
            const start = performance.now();
            for (let j=0;j<20;j++) operations[key](rows,recent,workspaces);
            samples[key].push((performance.now()-start)/20);
        }
    }
    results.push({windows:n,workspaces:w,baseline:summarize(samples.baseline),candidate:summarize(samples.candidate)});
}
console.log(JSON.stringify({unit:"ms per preparation",node:process.version,results},null,2));
