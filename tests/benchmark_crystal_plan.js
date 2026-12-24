// SPDX-License-Identifier: MIT
// CPU-side geometry only; no Canvas commands, paint, GPU or app startup.
const assert = require("node:assert/strict");
const { performance } = require("node:perf_hooks");
const load = require("./qml_js_loader");
const path = require("node:path");
if (!process.argv[2]) throw Error("usage: node tests/benchmark_crystal_plan.js /path/to/baseline/CrystalFinish.js");
const old = load(path.resolve(process.argv[2]));
const current = load("mallow-kit/CrystalFinish.js");
const geometries = [[260,150,24],[420,150,24],[1920,1080,24],[3840,2160,32]]
    .flatMap(g => [false,true].flatMap(d => [false,true].map(f => [...g,d,f])));
function baseline(args) {
    let sum = 0;
    for (const c of old.crystals(...args)) {
        sum += c.x + c.y + c.size + c.light;
        if(c.facet) for(const p of old.vertices(c)) sum += p[0] + p[1];
    }
    return sum;
}
function candidate(args) {
    let sum = 0;
    const plan = current.paintPlan(...args);
    const at = plan.at;
    for (let i=0;i<plan.length;i+=current.paintPlanStride) {
        sum += at(i) + at(i+1) + at(i+2) + at(i+3);
        if(at(i+4)) for(let j=5;j<13;j+=2) sum += at(i+j) + at(i+j+1);
    }
    return sum;
}
for(const g of geometries) assert.equal(candidate(g),baseline(g));
function summary(values) {
    const sorted = values.slice().sort((a,b)=>a-b);
    const p = q => sorted[Math.ceil(q*sorted.length)-1];
    return {p50:p(.50),p95:p(.95),p99:p(.99)};
}
function measure(fn, fixtures) {
    const t = performance.now();
    let sum=0;
    for(const args of fixtures) sum+=fn(args);
    return {ms:performance.now()-t,sum};
}
function run(mode, fixtures) {
    const raw = {baseline:[],candidate:[]};
    for(let i=-10;i<101;i++) {
        const pair = {};
        for(const key of (i%2===0?["baseline","candidate"]:["candidate","baseline"])) {
            if(key==="candidate") {
                current.paintPlans.clear();
                if(mode==="warm") for(const args of geometries) current.paintPlan(...args);
            }
            pair[key]=measure(key==="baseline"?baseline:candidate,fixtures);
            if(i>=0) raw[key].push(pair[key].ms);
        }
        assert.equal(pair.baseline.sum,pair.candidate.sum);
    }
    return {mode,plansPerSample:fixtures.length,baseline:summary(raw.baseline),candidate:summary(raw.candidate),raw};
}
const warm = Array.from({length:32},()=>geometries).flat();
const resize = Array.from({length:64},(_,i)=>[420+i,150,24,true,true]);
console.log(JSON.stringify({node:process.version,samples:101,units:"ms per fixture batch",results:[run("cold",geometries),run("warm",warm),run("resize",resize)]},null,2));
