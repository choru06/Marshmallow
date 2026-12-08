// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("./qml_js_loader")("ToolMath.js");
test("integer transfer durations do not gain a second from binary arithmetic", () => {
    for (let i=1;i<=100;i++) for (let j=1;j<=100;j++)
    for (const efficiency of [10,20,25,40,50,60,70,75,80,90,100]) {
        if (i*100%(j*efficiency)) continue;
        const expected=i*100/(j*efficiency);
        const p=M.transferPlan(String(i/100),"MB",String(j/100),"MB/s",String(efficiency),"time");
        assert.equal(p.ok,true);
        assert.equal(p.text,[Math.floor(expected/60) ? Math.floor(expected/60)+"분" : "",
            expected%60 ? expected%60+"초" : ""].filter(Boolean).join(" "));
    }
    assert.equal(M.transferPlan("0.4900001","MB","0.35","MB/s","70","time").text,"3초");
    assert.equal(M.transferPlan("0.4899999","MB","0.35","MB/s","70","time").text,"2초");
});
test("subnormal factors may yield a normal ratio; true overflow is still rejected", () => {
    const p=M.transferPlan("5e-324","B","5e-324","bps","100","time");
    assert.equal(p.ok,true); assert.equal(p.seconds,8); assert.equal(p.text,"8초");
    const rate=M.transferPlan("5e-324","B","","","100","rate","5e-324","s");
    assert.equal(rate.ok,true); assert.equal(rate.megabits,0.000008);
    assert.equal(M.transferPlan("1","GB","5e-324","bps","100","time").ok,false);
    assert.equal(M.transferPlan("5e-324","B","1","GB/s","100","time").ok,false);
});

test("settling noise never rounds away a meaningful fraction at large magnitudes", () => {
    assert.equal(M.settledTransferSeconds(1-Number.EPSILON),1);
    assert.equal(M.settledTransferSeconds(2+2*Number.EPSILON),2);
    assert.equal(M.settledTransferSeconds(0.9999999),0.9999999);
    assert.equal(M.settledTransferSeconds(1e15+0.25),1e15+0.25);
    assert.equal(Math.ceil(M.settledTransferSeconds(1e15+0.25)),1e15+1);
});
