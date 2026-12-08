// SPDX-License-Identifier: MIT
// Compare the JavaScript window search only, with no Qt or compositor timing.
const assert = require("node:assert/strict");
const path = require("node:path");
const {performance} = require("node:perf_hooks");
const load = require("./qml_js_loader.js");

if (process.argv.length !== 3) {
    console.error("usage: node tests/benchmark_window_query_plan.js /path/to/baseline/LauncherLogic.js");
    process.exit(2);
}

const implementations = {
    baseline: load(path.resolve(process.argv[2])),
    candidate: load("LauncherLogic.js")
};
const titles = ["Visual Studio Code", "시스템 설정", "Firefox", "카카오톡", "파일 관리자",
    "한글 문서 편집", "Blender 3D", "설정  화면", "ＦＩＲＥＦＯＸ", "한글", "Chrome", ""];
const apps = ["org.mozilla.Firefox.desktop", "org.kde.kate", "org.test.app"];
const rows = Array.from({length: 1000}, (_, i) => ({
    id: String(i),
    title: titles[i % titles.length] + " " + i,
    appId: apps[i % apps.length],
    icon: i % 2 ? "document" : "browser"
}));
const queries = ["no-such-window", "ㅅㅅㅌ", "gksrmf", "editor firefox", "파일관리자", "firefox"];
for (const query of queries) {
    const before = implementations.baseline.windowMatches(rows, query);
    const after = implementations.candidate.windowMatches(rows, query);
    assert.equal(after.length, before.length, query);
    assert.ok(Array.from(after).every((row, i) => row === before[i]), query);
}

function search(logic) {
    for (const query of queries) logic.windowMatches(rows, query);
}

for (let i = 0; i < 3; ++i) {
    search(implementations.baseline);
    search(implementations.candidate);
}
const samples = {baseline: [], candidate: []};
for (let i = 0; i < 101; ++i) {
    const order = i % 2 ? ["candidate", "baseline"] : ["baseline", "candidate"];
    for (const key of order) {
        const start = performance.now();
        search(implementations[key]);
        samples[key].push(performance.now() - start);
    }
}

function summarize(raw) {
    const sorted = [...raw].sort((a, b) => a - b);
    const rank = percentile => sorted[Math.ceil(percentile * sorted.length) - 1];
    return {samples: raw, p50: rank(0.50), p95: rank(0.95), p99: rank(0.99)};
}
console.log(JSON.stringify({
    unit: "ms per query batch", node: process.version, windows: rows.length, queries,
    baseline: summarize(samples.baseline), candidate: summarize(samples.candidate)
}, null, 2));
