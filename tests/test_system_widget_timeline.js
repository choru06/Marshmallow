// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const load = require("./qml_js_loader.js");
const m = load("SystemMetrics.js");
test("spoken summaries reflect the exact observed interval", () => {
    assert.equal(m.timedTrendSummary([], "CPU"), "");
    assert.equal(m.timedTrendSummary([{at:1,value:7}], "CPU"), "");
    assert.equal(m.timedTrendSummary([{at:1,value:0},{at:1,value:100}], "CPU"), "");
    assert.equal(m.timedTrendSummary([{at:1,value:0},{at:2,value:101}], "CPU"), "");
    assert.equal(m.timedTrendSummary([{at:1,value:10},{at:501,value:30}], "CPU"), "CPU 관측 500밀리초 최저 10%, 최고 30%");
    assert.equal(m.timedTrendSummary([{at:1000,value:70},{at:4000,value:50}], "RAM"), "RAM 관측 3초 최저 50%, 최고 70%");
    assert.equal(m.timedTrendSummary([{at:1000,value:70},{at:4001,value:50}], "RAM"), "RAM 관측 3.001초 최저 50%, 최고 70%");
});
test("timed summaries remain consistent with the inherited bounded history", () => {
    for (let step=1;step<=4500;step+=73) {
        let points=[];
        for(let i=0;i<100;i++) {
            points=m.timedSample(points,i%101,i*step,60000,60);
            if(points.length<2) continue;
            const span=points[points.length-1].at-points[0].at;
            const time=span<1000 ? span+"밀리초":span/1000+"초";
            const v=points.map(p=>p.value);
            assert.equal(m.timedTrendSummary(points,"CPU"),"CPU 관측 "+time+" 최저 "+Math.min(...v)+"%, 최고 "+Math.max(...v)+"%");
        }
    }
});
