// SPDX-License-Identifier: MIT
// Run from candidate: node tests/benchmark_snapshot_search.js BASELINE CANDIDATE
// Compare the actual checked-out JS modules; no Qt/paint timings.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const {performance} = require("node:perf_hooks");
const {execFileSync} = require("node:child_process");
function load(root) {
    const context = vm.createContext({});
    const filename = path.join(root, "companion-shell/WorldClock.js");
    vm.runInContext(fs.readFileSync(filename, "utf8").replace(/^\.pragma library\s*$/m, ""), context);
    return context;
}
const [base, candidate] = process.argv.slice(2);
if (!base || !candidate) throw Error("Provide baseline and candidate checkouts");
function revision(root) {
    if (execFileSync("git", ["-C", root, "status", "--porcelain", "--untracked-files=no"], {encoding:"utf8"}).trim())
        throw Error("Tracked checkout changes: " + root);
    return execFileSync("git", ["-C", root, "rev-parse", "HEAD"], {encoding:"utf8"}).trim();
}
const revisions = [revision(base), revision(candidate)];
assert.notEqual(...revisions);
const old = load(base), next = load(candidate);
const zones = Array.from({length:1000}, (_, i) =>
    ["America/", "Europe/", "Asia/", "Pacific/"][i % 4] + "Region_" + i)
    .concat(Array.from(old.cities, c => c.zone), ["UTC", "asia/seoul", "", null, {}, "UTC"]);
const queries = ["", "서울", "한국", "뉴욕", "new york", "new_york", "Asia 서울", "America", "지역",
    "ＲＥＧＩＯＮ", "Region_1", "region 5", "GMT+5", "   ", "/_-", "asia/seoul"];
const samples = 100, batch = 30;
const oldRows = q => Array.from(old.systemZoneFilter(zones, q), id => ({id, label:old.systemZoneLabel(id)}));
let index = next.buildSystemZoneIndex(zones);
const newRows = q => Array.from(next.filterSystemZoneIndex(index, q), row => ({id:row.id, label:row.label}));
for (const q of queries) assert.deepEqual(oldRows(q), newRows(q));
let sink = 0;
function measure(method, rebuild) {
    const start = performance.now();
    for (let i = 0; i < batch; i++) {
        const q = queries[i % queries.length];
        if (method === "candidate" && rebuild) index = next.buildSystemZoneIndex(zones);
        // Do not add conversion/verification work to either measured path.
        const rows = method === "baseline" ? old.systemZoneFilter(zones, q).map(id => ({id, label:old.systemZoneLabel(id)}))
            : next.filterSystemZoneIndex(index, q);
        sink += rows.length;
    }
    return performance.now() - start;
}
function stats(values) {
    const ordered = values.slice().sort((a,b)=>a-b);
    return Object.fromEntries([50,95,99].map(p => ["p"+p, ordered[Math.ceil(ordered.length*p/100)-1]]));
}
const results = {};
for (const rebuild of [false, true]) {
    const raw = {baseline:[], candidate:[]};
    measure("baseline", rebuild); measure("candidate", rebuild);
    for (let i=0; i<samples; i++)
        for (const method of i % 2 ? ["candidate","baseline"] : ["baseline","candidate"])
            raw[method].push(measure(method, rebuild));
    results[rebuild ? "new_snapshot_each_query" : "reused_snapshot"] = {raw, baseline:stats(raw.baseline), candidate:stats(raw.candidate)};
}
assert.deepEqual([revision(base),revision(candidate)],revisions);
console.log(JSON.stringify({scope:"30-query JS batches, no rendering", revisions, node:process.version, samples,batch,
    catalogInputs:zones.length, results, sink}, null, 2));
