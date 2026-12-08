// SPDX-License-Identifier: MIT
// Run with Node from a checkout. Pass the pre-change StandaloneLogic.js path.
const {performance} = require("node:perf_hooks");
const path = require("node:path");
const load = require("./qml_js_loader");
if (process.argv.length !== 3) {
    console.error("usage: node tests/benchmark_dock_window_scan.js /path/to/baseline/StandaloneLogic.js");
    process.exit(2);
}
const before = load(path.resolve(process.argv[2]));
const after = load("standalone/StandaloneLogic.js");
const caps = ["window-focus", "window-minimize"];
let sink = 0;
function run(impl, rows, iterations) {
    const start = performance.now();
    for (let i = 0; i < iterations; i++)
        sink += Number(impl.dockAction(rows, "app" + (i % 8), "DP-" + (1 + i % 2), caps).row.id);
    return (performance.now() - start) * 1000 / iterations;
}
const median = values => values.sort((a, b) => a - b)[4];
for (const n of [64, 256, 1024, 4096]) {
    const rows = Array.from({length: n}, (_, i) => ({id: String(i), appId: "app" + (i % 8),
        output: "DP-" + (1 + Math.floor(i / 8) % 2), active: i === 17, minimized: false, minimizable: true}));
    const iterations = Math.max(1500, Math.floor(2e6 / n));
    run(before, rows, iterations);
    run(after, rows, iterations);
    const a = [], b = [];
    for (let j = 0; j < 9; j++) {
        if (j % 2) { b.push(run(after, rows, iterations)); a.push(run(before, rows, iterations)); }
        else { a.push(run(before, rows, iterations)); b.push(run(after, rows, iterations)); }
    }
    const old = median(a), improved = median(b);
    console.log(JSON.stringify({windows: n, iterations, beforeUs: old, afterUs: improved, speedup: old / improved}));
}
console.log("checksum", sink);
