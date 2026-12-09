// SPDX-License-Identifier: MIT
// Actual old history binding vs current builder; no QML model/render time.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {performance} = require('node:perf_hooks');
if (!process.argv[2] || !process.argv[3]) throw Error('usage: node tests/benchmark_notification_history.js OLD_POLICY.js OLD_NOTIFICATIONS.qml');
function context(file) {
    const ctx=vm.createContext({});
    vm.runInContext(fs.readFileSync(file,'utf8').replace(/^\.pragma library\s*/,''),ctx);
    return ctx;
}
const old = context(process.argv[2]);
const current = context(path.join(__dirname,'../companion-shell/NotificationPolicy.js'));
const qml=fs.readFileSync(process.argv[3],'utf8');
const match=qml.match(/readonly property var history: \{([\s\S]*?)\n    \}/);
if (!match) throw Error('baseline history binding missing');
const baseline = vm.runInContext('(function(Policy,notes,searchOpen){'+match[1]+'})',old);
const owner={};
function notes(size, rich) {
    return Array.from({length:size},(_,id)=>({id,appName:' Mail '+(id%7)+' ',summary:'제목 '+id,
        body: rich ? ('<b title="x>y">ＡＢＣ</b> &amp; &#x1F600; 회의 한글<br/> '+id+' ').repeat(20) : 'plain notification '+id}));
}
function run(mode, size, rich) {
    const initial=notes(size,rich);
    const updated=initial.map((item,i)=>i===5?{...item,body:item.body+' 새 본문'}:item);
    const sets=mode==='update'?Array.from({length:12},(_,i)=>i%2?initial:updated):[initial];
    const open=mode!=='closed';
    const expected=sets.map(items=>baseline(old,items,open));
    const raw={baseline:[],candidate:[]};
    for(let i=-10;i<101;i++) {
        for(const key of i%2===0?['baseline','candidate']:['candidate','baseline']) {
            const build=current.createHistoryBuilder();
            if(key==='candidate' && mode==='update') build(initial,true,owner,true);
            const t=performance.now();
            const results=sets.map(items=>key==='baseline'?baseline(old,items,open):build(items,open,owner,true));
            const elapsed=performance.now()-t;
            assert.equal(JSON.stringify(results),JSON.stringify(expected));
            if(i>=0) raw[key].push(elapsed);
        }
    }
    function summary(samples) {
        const sorted=samples.slice().sort((a,b)=>a-b);
        const p=q=>sorted[Math.ceil(q*sorted.length)-1];
        return {p50:p(.50),p95:p(.95),p99:p(.99)};
    }
    return {mode,size,rich,rebuilds:sets.length,raw,summary:{baseline:summary(raw.baseline),candidate:summary(raw.candidate)}};
}
console.log(JSON.stringify({node:process.version,units:'ms per fixture batch',samples:101,
    results:[run('cold',100,true),run('update',100,true),run('update',100,false),run('closed',100,false)]},null,2));
