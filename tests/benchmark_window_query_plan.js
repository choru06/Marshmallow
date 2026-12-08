// SPDX-License-Identifier: MIT
// CPU-only comparison; no Qt paint, compositor or input latency.
const assert = require("node:assert/strict");
const {performance} = require("node:perf_hooks");
const load = require("./qml_js_loader.js");
if (!process.argv[2]) throw Error("pass baseline LauncherLogic.js");
const baseline = load(require("node:path").resolve(process.argv[2]));
const candidate = load("LauncherLogic.js");
const titles = ["Visual Studio Code","시스템 설정","Firefox","카카오톡","파일 관리자",
    "한글 문서 편집","Blender 3D","설정  화면","ＦＩＲＥＦＯＸ","한글","Chrome",""];
const rows = Array.from({length:1000},(_,i)=>({id:String(i),title:titles[i%titles.length]+" "+i,
    appId:["org.mozilla.Firefox.desktop","org.kde.kate","org.test.app"][i%3],icon:i%2?"document":"browser"}));
const queries = ["no-such-window","ㅅㅅㅌ","gksrmf","editor firefox","파일관리자"];
for (const query of queries)
    assert.deepEqual(Array.from(candidate.windowMatches(rows,query),r=>r.id),
        Array.from(baseline.windowMatches(rows,query),r=>r.id));
function work(logic) { for (const query of queries) logic.windowMatches(rows,query); }
for(let i=0;i<3;i++){work(baseline);work(candidate);}
const samples = {baseline:[], candidate:[]};
for(let i=0;i<101;i++) for(const [name,logic] of (i%2?
    [["candidate",candidate],["baseline",baseline]]:[["baseline",baseline],["candidate",candidate]])){
    const start = performance.now(); work(logic); samples[name].push(performance.now()-start);
}
function summarize(raw){
    const sorted=[...raw].sort((a,b)=>a-b);
    const rank=p=>sorted[Math.ceil(p*sorted.length)-1];
    return {samples:raw,p50:rank(.5),p95:rank(.95),p99:rank(.99)};
}
console.log(JSON.stringify({scope:"5 searches over 1000 synthetic window rows, warm JS runtime",
    node:process.version,baseline:summarize(samples.baseline),candidate:summarize(samples.candidate)},null,2));
