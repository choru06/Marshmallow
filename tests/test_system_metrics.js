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
    const older = metrics.parseCpu("cpu 1 2 3 4");
    assert.deepEqual({total: older.total, idle: older.idle}, {total: 10, idle: 4});
    assert.equal(metrics.cpuPercent(older, metrics.parseCpu("cpu 2 2 3 5")), 50);
});
test("aggregate CPU parsing does not split the discarded proc stat lines", () => {
    const vm = require("node:vm");
    const first = "cpu 100 20 30 400 10 5 6 9 20 10";
    const expected = JSON.stringify(metrics.parseCpu(first));
    metrics.fixtureStat = first + "\n" + "cpu0 1 2 3 4\n".repeat(4096) + "intr " + "0 ".repeat(100000);
    try {
        const result = vm.runInContext(`(() => {
            const split = String.prototype.split;
            String.prototype.split = function(separator, ...args) {
                if (separator === "\\n") throw new Error("unexpected full line split");
                return split.call(this, separator, ...args);
            };
            try { return JSON.stringify(parseCpu(fixtureStat)); }
            finally { String.prototype.split = split; }
        })()`, metrics);
        assert.equal(result, expected);
    } finally { delete metrics.fixtureStat; }
});
test("aggregate CPU parsing preserves the first line boundary", () => {
    const first = "cpu 1 2 3 4";
    const expected = JSON.stringify(metrics.parseCpu(first));
    for (const text of [first, first + "\n", first + "\r\ninvalid", first + "\nnot counters"]) {
        assert.equal(JSON.stringify(metrics.parseCpu(text)), expected);
    }
    for (const text of ["\n" + first, "cpu0 1 2 3 4\n" + first, "cpu 1 2\n" + first]) {
        assert.equal(metrics.parseCpu(text), null);
    }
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
test("a backwards individual CPU counter invalidates only that interval", () => {
    const baseline = metrics.parseCpu("cpu 100 20 30 400 10 5 6 9");
    const reset = metrics.parseCpu("cpu 90 20 80 450 10 5 6 9");
    const memory = "MemTotal: 8192 kB\nMemAvailable: 2048 kB";
    assert.deepEqual({...metrics.reading(baseline, reset, memory)},
        {cpuPercent: null, memPercent: 75, memUsedMb: 6, memTotalMb: 8});
    assert.equal(metrics.cpuPercent(reset, metrics.parseCpu("cpu 100 20 80 490 10 5 6 9")), 20);
    // iowait can decrease while the combined idle count still grows.
    assert.equal(metrics.cpuPercent(baseline, metrics.parseCpu("cpu 120 20 30 450 5 5 6 9")), null);
    assert.equal(metrics.cpuPercent(baseline, metrics.parseCpu("cpu 120 20 30 450")), null);
});
test("unsafe CPU counters and their sum cannot become a usage figure", () => {
    for (const text of ["cpu 9007199254740992 0 0 0", "cpu 9007199254740991 1 0 0",
                        "cpu " + "9".repeat(400) + " 0 0 0"])
        assert.equal(metrics.parseCpu(text), null);
    const large = metrics.parseCpu("cpu 9007199254740000 0 0 0");
    assert.equal(metrics.cpuPercent(large, metrics.parseCpu("cpu 9007199254740001 0 0 1")), 50);
});
test("invalid or unsafe memory counters cannot appear as RAM usage", () => {
    for (const text of ["MemTotal: 9007199254740992 kB\nMemAvailable: 1 kB",
                        "MemTotal: " + "9".repeat(400) + " kB\nMemAvailable: 0 kB",
                        "MemTotal: 8192 kB\nMemAvailable: 2048 kB\nMemAvailable: broken",
                        "MemTotal: 8192 kB\nMemAvailable: 2048 kB\nMemTotal: 8 MB"])
        assert.equal(metrics.parseMemory(text), null);
    const first = metrics.parseCpu("cpu 10 0 0 90");
    const next = metrics.parseCpu("cpu 60 0 0 140");
    assert.deepEqual({...metrics.reading(first, next, "MemTotal: invalid")},
        {cpuPercent: 50, memPercent: null, memUsedMb: null, memTotalMb: null});
});
test("sparkline history keeps a fixed window and skips invalid samples", () => {
    let history = [];
    for (const value of [10, NaN, -1, null, undefined, "x", 150, 20]) history = metrics.pushSample(history, value, 3);
    assert.deepEqual([...history], [10, 100, 20]);
    history = metrics.pushSample(history, 30, 3);
    assert.deepEqual([...history], [100, 20, 30]);
    const original = [1, 2];
    metrics.pushSample(original, 3, 5);
    assert.deepEqual(original, [1, 2]);
    assert.equal(metrics.trendSummary([5], "CPU"), "");
    assert.equal(metrics.trendSummary([12.4, 80, 40], "CPU"), "CPU 최근 1분 최저 12%, 최고 80%");
});
test("sparkline uses elapsed time, clips history and replaces equal timestamps", () => {
    let h = [];
    for (const [at,value] of [[1000,0],[2000,100],[5000,50],[5000,60]]) h=metrics.timedSample(h,value,at,60000,60);
    assert.equal(h.length,3);
    assert.equal(h[2].value,60);
    const p=metrics.sparkPoints(h,5000,60000,62,22);
    assert.equal(p[2].x,61);
    assert.ok(Math.abs((p[2].x-p[1].x)-3)<1e-10);
    assert.ok(Math.abs((p[1].x-p[0].x)-1)<1e-10);
    assert.equal(p[0].y,21);
    assert.equal(p[1].y,1);
    assert.equal(p[2].y,9);
    h=metrics.timedSample(h,10,65001,60000,60);
    assert.equal(h.length,1);
    assert.equal(metrics.timedSample(h,null,66000,60000,60).length,0);
    assert.equal(metrics.timedSample(h,10,1000,60000,60).length,1);
});
test("timed samples remain bounded and pixel positions are finite over resize", () => {
    let h=[];
    for(let i=0;i<1000;i++){
        h=metrics.timedSample(h,i%101,i*1000,60000,60);
        assert.ok(h.length<=60);
        for(const width of [2,40,200]){
            const p=metrics.sparkPoints(h,i*1000,60000,width,18);
            for(let j=0;j<p.length;j++){
                assert.ok(p[j].x>=1&&p[j].x<=width-1&&p[j].y>=1&&p[j].y<=17);
                if(j)assert.ok(p[j].x>p[j-1].x || width===2);
            }
        }
    }
});

test("CPU resumes with a fresh baseline after a sampling gap or clock correction", () => {
    const first = metrics.parseCpu("cpu 10 0 0 90");
    const next = metrics.parseCpu("cpu 60 0 0 140");
    const third = metrics.parseCpu("cpu 70 0 0 230");
    const memory = "MemTotal: 8192 kB\\nMemAvailable: 2048 kB".replace("\\n", "\n");
    for (const at of [999, 1000, 5501, 61000, NaN, Infinity]) {
        const baseline = metrics.continuousCpuBaseline(first, 1000, at, 3000);
        assert.equal(baseline, null);
        assert.deepEqual({...metrics.reading(baseline, next, memory)},
            {cpuPercent: null, memPercent: 75, memUsedMb: 6, memTotalMb: 8});
    }
    for (const at of [1001, 2000, 4000, 5500])
        assert.equal(metrics.continuousCpuBaseline(first, 1000, at, 3000), first);
    assert.equal(metrics.continuousCpuBaseline(first, -1, 1000, 3000), null);
    assert.equal(metrics.continuousCpuBaseline(first, 1000, 1001, 0), null);
    assert.equal(metrics.continuousCpuBaseline(null, 1000, 2000, 3000), null);
    assert.equal(metrics.continuousCpuBaseline(first, 1000, 9000, 6000), first);
    assert.equal(metrics.reading(metrics.continuousCpuBaseline(next, 61000, 62000, 3000), third, memory).cpuPercent, 10);
});
test("sparkline reserves only useful space, leaving the metric label first", () => {
    for (let available=0;available<=400;available++) for (let label=0;label<=200;label+=5)
        for (const allowed of [false,true]) {
            const w=metrics.sparklineWidth(available,label,4,allowed);
            assert.equal(w,allowed && available-label-4>=16 ? Math.min(40,available-label-4) : 0);
            assert.ok(w===0 || label+4+w<=available);
        }
    for (const invalid of [NaN,Infinity,-1]) {
        assert.equal(metrics.sparklineWidth(invalid,40,4,true),0);
        assert.equal(metrics.sparklineWidth(100,invalid,4,true),0);
        assert.equal(metrics.sparklineWidth(100,40,invalid,true),0);
    }
});
console.log(count + " system metrics tests passed");
