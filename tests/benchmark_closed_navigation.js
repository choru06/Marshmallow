// SPDX-License-Identifier: MIT
// Reproducible same-process CPU comparison; not Qt/Wayland or cold boot.
const assert = require('node:assert/strict');
const {performance} = require('node:perf_hooks');
const path = require('node:path');
const load = require('./qml_js_loader.js');
if (!process.argv[2]) throw new Error('usage: node tests/benchmark_closed_navigation.js BASELINE_LAUNCHER_JS');
const base = load(path.resolve(process.argv[2]));
const candidate = load('LauncherLogic.js');
const features = Object.fromEntries(base.settingPages.filter(e=>e.feature).map(e=>[e.feature,true]));
features.modules = Array.from(base.inputSettingModules);
const queries = ['화면','설정','font','screen','system','ㄱㄲ','ㄹㅑㄱㄷ래ㅌ','색상','앱','모드',
                 '없는검색','고대비','network','brightness','디스플레이','  배경  '];
for (const query of queries)
    assert.deepEqual(Array.from(base.settingSuggestions(query,features),e=>e.id),
                     Array.from(candidate.settingSuggestions(query,features),e=>e.id));
function compare(work) {
    for (let i=0;i<3;i++) {work(base,false);work(candidate,true);}
    const times=[[],[]];
    for (let i=0;i<101;i++)
        for (const index of [i%2,1-i%2]) {
            const start=performance.now();
            work(index?candidate:base,Boolean(index));
            times[index].push(performance.now()-start);
        }
    function summary(values) {
        const sorted=[...values].sort((a,b)=>a-b);
        return {p50:sorted[50],p95:sorted[95],p99:sorted[99],samples_ms:values};
    }
    return {baseline:summary(times[0]),candidate:summary(times[1])};
}
const build = compare((logic,lean)=>{
    for (let i=0;i<30;i++) {
        logic.buildIndex(logic.settingPages,!lean);
        logic.buildIndex(logic.filePlaces,!lean);
    }
});
const suggest = compare(logic=>{
    for(let i=0;i<20;i++)
        for(const query of queries) logic.settingSuggestions(query,features,[]);
});
console.log(JSON.stringify({node:process.version,
    scope:'warm JS CPU; batch timings, 101 alternating samples',
    settings:base.settingPages.length,places:base.filePlaces.length,
    build_30_pairs:build,suggest_320_queries:suggest},null,2));
