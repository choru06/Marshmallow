// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader.js")("SystemMetrics.js");
test("graph capacity is reserved independently of observation count",()=>{
    assert.deepEqual({...G.metricLayout(100,56,40,4,false)}, {width:100,labelWidth:56,labelX:0,graphWidth:40,graphX:60});
    assert.deepEqual({...G.metricLayout(100,56,40,4,true)}, {width:100,labelWidth:56,labelX:44,graphWidth:40,graphX:0});
    assert.equal(G.metricLayout(99,56,40,4,false).graphWidth,0);
    assert.equal(G.metricLayout(24,56,40,4,false).labelWidth,24);
});
test("label and graph geometry remains bounded under resize and RTL",()=>{
    for(const w of [0,1,8,24,48,56,72,80,99,100,101,120,200,400,NaN,Infinity])
    for(const t of [0,1,24,56,56.25,80,100,200,NaN])
    for(const g of [0,1,40,80,NaN])for(const gap of [0,4,12,NaN])for(const mirror of [false,true]){
        const x=G.metricLayout(w,t,g,gap,mirror), W=Number.isFinite(w)?w:0;
        assert.ok(Object.values(x).every(Number.isFinite));
        assert.ok(x.width<=W&&x.labelX+x.labelWidth<=x.width&&x.graphX+x.graphWidth<=x.width);
        if(x.graphWidth>0)assert.ok(mirror?x.graphX+x.graphWidth<=x.labelX:x.labelX+x.labelWidth<=x.graphX);
    }
});
