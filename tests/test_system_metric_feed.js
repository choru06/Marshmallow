// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const feed = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/SystemMetricFeed.js"), "utf8").replace(/^\.pragma library\s*$/m, ""), feed);
const reading = {cpuPercent: 32, memPercent: 75, memUsedMb: 6, memTotalMb: 8};
const old = {...reading, cpuPercent: 5};
const fallback = {...reading, cpuPercent: 9};
const record = value => ({version: 1, kind: "device", service: "system-metrics", ok: true, value: {systemMetrics: value}});
const plain = value => JSON.parse(JSON.stringify(value));
test("accepts exact and partial native readings including zero and unknown CPU", () => {
    for (const value of [reading, {...reading, cpuPercent: null}, {...reading, cpuPercent: 0},
        {cpuPercent: 100, memPercent: null, memUsedMb: null, memTotalMb: null}]) {
        assert.equal(feed.validReading(value), true);
        assert.deepEqual(plain(feed.decodeRecord(record(value))), value);
    }
    assert.equal(feed.decodeRecord(record(null)), null);
});
test("malformed, incompatible and failed records become unknown", () => {
    for (const bad of [{...reading, cpuPercent: -1}, {...reading, cpuPercent: 101}, {...reading, cpuPercent: 1.5},
        {...reading, memPercent: "75"}, {...reading, memUsedMb: 9}, {...reading, memTotalMb: -1},
        {...reading, memTotalMb: Number.MAX_SAFE_INTEGER + 1}, {...reading, memUsedMb: null}, [], {}, undefined]) {
        assert.equal(feed.validReading(bad), false);
        assert.equal(feed.decodeRecord(record(bad)), null);
    }
    for (const bad of [null, {...record(reading), version: 2}, {...record(reading), ok: false},
        {...record(reading), kind: "window"}, {...record(reading), service: "other"}])
        assert.equal(feed.decodeRecord(bad), null);
});
test("dedicated events win over delayed diagnostics and periodic fallback", () => {
    assert.deepEqual(plain(feed.selectReading({systemMetrics: reading, serviceDiagnostics: {systemMetrics: old}}, fallback)), reading);
    assert.equal(feed.selectReading({systemMetrics: null, serviceDiagnostics: {systemMetrics: old}}, fallback), null);
    assert.equal(feed.selectReading({systemMetrics: {...reading, cpuPercent: 101}, serviceDiagnostics: {systemMetrics: old}}, fallback), null);
});
test("legacy diagnostics and fallback work only when dedicated events are absent", () => {
    assert.deepEqual(plain(feed.selectReading({serviceDiagnostics: {systemMetrics: old}}, fallback)), old);
    assert.equal(feed.selectReading({serviceDiagnostics: {systemMetrics: null}}, fallback), null);
    assert.deepEqual(plain(feed.selectReading({serviceDiagnostics: {systemMetrics: "invalid"}}, fallback)), fallback);
    assert.deepEqual(plain(feed.selectReading({}, fallback)), fallback);
    assert.equal(feed.selectReading({}, undefined), null);
});
