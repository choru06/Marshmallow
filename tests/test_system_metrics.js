// SPDX-License-Identifier: MIT
// CPU and memory figures for the 기기 상태 card, parsed from /proc text.
const assert = require("node:assert/strict");
const load = require("./qml_js_loader.js");
const metrics = load("SystemMetrics.js");
let count = 0;
function test(name, run) { run(); count++; console.log("PASS " + name); }

test("cpu samples use the first eight counters and count iowait as idle", () => {
    const first = metrics.parseCpu("cpu 100 20 30 400 10 5 6 9 20 10\ncpu0 1 2 3 4");
    const next = metrics.parseCpu("cpu 120 20 40 460 20 5 6 9 999 999");
    assert.deepEqual({total: first.total, idle: first.idle}, {total: 580, idle: 410});
    assert.equal(metrics.cpuPercent(first, next), 30);
    assert.deepEqual({...metrics.parseCpu("cpu 1 2 3 4")}, {total: 10, idle: 4});
});
test("invalid lines, resets and an unchanged sample give no figure", () => {
    for (const text of ["", "cpu0 1 2 3 4", "cpu 1 2 3", "cpu 1 2 nope 4"]) assert.equal(metrics.parseCpu(text), null);
    const sample = metrics.parseCpu("cpu 100 20 30 400 10");
    assert.equal(metrics.cpuPercent(sample, sample), null);
    assert.equal(metrics.cpuPercent(sample, metrics.parseCpu("cpu 1 2 3 4")), null);
    assert.equal(metrics.cpuPercent(null, sample), null);
});
test("memory needs one valid total and available value in kB", () => {
    assert.deepEqual({...metrics.parseMemory("MemTotal: 8192 kB\nMemFree: 1 kB\nMemAvailable: 2048 kB\n")},
        {memUsedMb: 6, memTotalMb: 8, memPercent: 75});
    for (const text of ["", "MemTotal: 100 kB", "MemTotal: 0 kB\nMemAvailable: 0 kB", "MemTotal: 1 kB\nMemAvailable: 2 kB",
                        "MemTotal: 1 MB\nMemAvailable: 0 kB", "MemTotal: 1 kB\nMemTotal: 1 kB\nMemAvailable: 0 kB"])
        assert.equal(metrics.parseMemory(text), null);
});
test("a reading keeps memory while the first cpu sample is still alone", () => {
    const memory = "MemTotal: 1000 kB\nMemAvailable: 500 kB";
    const first = metrics.parseCpu("cpu 10 0 0 90");
    assert.deepEqual({...metrics.reading(null, first, memory)},
        {cpuPercent: null, memPercent: 50, memUsedMb: 0, memTotalMb: 0});
    assert.equal(metrics.reading(first, metrics.parseCpu("cpu 60 0 0 140"), memory).cpuPercent, 50);
    assert.equal(metrics.reading(null, null, ""), null);
});
console.log(count + " system metrics tests passed");
