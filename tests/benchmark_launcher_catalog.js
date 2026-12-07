// SPDX-License-Identifier: MIT
// Synthetic JS-only comparison of repeated drawer opens; not a Qt frame test.
const { performance } = require("node:perf_hooks");
const { buildIndex, ranked, createRanker } = require("./qml_js_loader.js")("LauncherLogic.js");

const applications = Array.from({length: 1500}, (_, i) => ({
    id: "org.test.app" + i,
    name: ["Visual Studio Code", "카카오톡", "Firefox", "계산기", "파일 관리자"][i % 5] + " " + i,
    keywords: ["editor", "문서", String(i)],
    categories: [i % 2 ? "Office" : "Utility"]
}));
const opens = 100;
function measure(work) {
    const start = performance.now();
    let count = 0;
    for (let i = 0; i < opens; ++i) count += work(i).length;
    return {ms: performance.now() - start, count};
}
// Warm up the engine equally before recording, then include one index build
// on the shared path. No machine-dependent timing assertion.
ranked(buildIndex(applications), "", "");
createRanker(buildIndex(applications))("", "");
const baseline = measure(() => ranked(buildIndex(applications), "", ""));
const start = performance.now();
const rank = createRanker(buildIndex(applications));
const cached = measure(() => rank("", ""));
const shared = {ms: performance.now() - start, count: cached.count};
if (baseline.count !== shared.count) throw Error("result count mismatch");
console.log(JSON.stringify({apps: applications.length, opens, baseline, shared,
    speedup: baseline.ms / shared.ms}, null, 2));
