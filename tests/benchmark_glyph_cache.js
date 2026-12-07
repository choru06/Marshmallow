// SPDX-License-Identifier: MIT
// CPU-only LRU benchmark; pass a checked-out baseline GlyphCache.js as argv[2].
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {performance} = require("node:perf_hooks");
const path = require("node:path");
function load(file) {
    return new Function(fs.readFileSync(file, "utf8").replace(/^\.pragma library\s*/m, "")
        + "\nreturn {store,url};")();
}
const current = path.join(__dirname, "../companion-shell/GlyphCache.js");
const tones = Array.from({length:256}, (_, i) => "#" + i.toString(16).padStart(6, "0"));
function run(file) {
    const cache = load(file);
    cache.store("icon.svg", '<svg fill="#212121" stroke="currentColor"/>');
    for (const tone of tones) cache.url("icon.svg", tone);
    let sum = 0;
    const start = performance.now();
    for (let i = 0; i < 300000; ++i) sum += cache.url("icon.svg", tones[(i * 73) % 256]).length;
    return {ms: performance.now() - start, checksum: sum};
}
const improved = run(current);
const baseline = process.argv[2] ? run(process.argv[2]) : null;
if (baseline) assert.equal(baseline.checksum, improved.checksum);
console.log(JSON.stringify({iterations:300000, improved, baseline,
    speedup: baseline ? baseline.ms / improved.ms : null}, null, 2));
