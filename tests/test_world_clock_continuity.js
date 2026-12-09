// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/WorldClockTool.qml"),"utf8");
function fixture(){
    const s={copyGeneration:0,copyPayload:"09:30",copyRetry:false,copyDispatching:false,writes:[],
        copyRequested(v){s.writes.push(v)}};
    const ctx=vm.createContext(s);
    for(const name of ["copyIntent","copyReading","rowColumns"]){
        const m=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],ctx);
    }
    const changed=qml.match(/    onCopyPayloadChanged: \{([^]*?)\n    \}/)[1];
    s.change=v=>{if(s.copyPayload!==v){s.copyPayload=v;vm.runInContext(changed,ctx)}};
    return s;
}
test("minute, city, DST or withdrawal changes invalidate even a reverted payload",()=>{
    for(const next of ["09:31","London","UTC-5",""])for(const revert of [false,true]){
        const s=fixture(),a=s.copyIntent();
        s.change(next);if(revert)s.change(a.payload);
        assert.equal(s.copyReading(a),false);assert.equal(s.writes.length,0);
        assert.equal(s.copyRetry,!!s.copyPayload);
        if(s.copyPayload)assert.equal(s.copyReading(s.copyIntent()),true);
    }
});
test("unchanged conversion and reentrant click dispatch exactly once",()=>{
    const s=fixture(),a=s.copyIntent();s.change("09:30");
    s.copyRequested=v=>{s.writes.push(v);assert.equal(s.copyReading(s.copyIntent()),false)};
    assert.equal(s.copyReading(a),true);assert.deepEqual(s.writes,["09:30"]);
});
test("readout reflows at the actual text-width boundary",()=>{
    const s=fixture();
    for(const w of [0,48,80,150,200,300,500,NaN])
    for(const r of [0,40,80,140,200,NaN])for(const f of [12,16,24,36,NaN])
    for(const g of [0,8,16,NaN]){
        const safe=n=>Number.isFinite(n)?Math.max(0,n):0;
        assert.equal(s.rowColumns(w,r,f,g),safe(w)>=Math.ceil(safe(r))+2+Math.max(80,5*safe(f))+safe(g)?2:1);
    }
});
