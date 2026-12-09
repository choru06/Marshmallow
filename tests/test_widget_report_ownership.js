// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const layout = require("./qml_js_loader.js")("WidgetLayout.js");
const report = (width,omitted) => ({width,height:600,columns:1,cards:[],omitted});
const update = layout.updateReport;

test("new owner can claim an unmeasured output without exposing a predecessor", () => {
    let state = layout.emptyReportState();
    state = update(state,"DP-1",report(1000,["memo"]),1);
    const original = state;
    state = update(state,"DP-1",null,2);
    assert.equal(state.layouts["DP-1"],undefined);
    assert.equal(state.overflow["DP-1"],undefined);
    assert.equal(original.layouts["DP-1"].width,1000);
    assert.equal(update(state,"DP-1",report(900,["timer"]),1),state);
    assert.equal(update(state,"DP-1",null,1,true),state);
    state = update(state,"DP-1",report(1600,["clock"]),2);
    assert.equal(state.layouts["DP-1"].width,1600);
    assert.equal(state.overflow["DP-1"].join(),"clock");
});

test("temporary disable and retirement have distinct owner lifetimes", () => {
    let state = update(layout.emptyReportState(),"DP-1",report(1600,["memo"]),2);
    state = update(state,"DP-1",null,2);
    assert.equal(update(state,"DP-1",report(1000,[]),1),state);
    state = update(state,"DP-1",report(1600,[]),2);
    assert.equal(state.overflow["DP-1"],undefined);
    state = update(state,"DP-1",null,2,true);
    assert.equal(state.layouts["DP-1"],undefined);
    assert.equal(update(state,"DP-1",report(1600,["memo"]),2),state);
    assert.equal(update(state,"DP-1",report(1000,["timer"]),1),state);
    state = update(state,"DP-1",report(1200,["timer"]),3);
    assert.equal(state.layouts["DP-1"].width,1200);
    assert.equal(state.overflow["DP-1"].join(),"timer");
});

test("screen keys are independent, even if an output name resembles an object property", () => {
    let state = update(layout.emptyReportState(),"__proto__",report(800,["clock"]),1);
    state = update(state,"DP-2",report(1800,["media"]),2);
    assert.equal(state.layouts["__proto__"].width,800);
    assert.equal(Object.getPrototypeOf(state.layouts),null);
    state = update(state,"__proto__",null,1,true);
    assert.equal(state.layouts["__proto__"],undefined);
    assert.equal(state.layouts["DP-2"].width,1800);
    assert.equal(state.overflow["DP-2"].join(),"media");
    for (const owner of [-1,NaN,Infinity,0.5,Number.MAX_SAFE_INTEGER+1])
        assert.equal(update(state,"DP-2",null,owner),state);
});

test("late publish, clear and release permutations cannot overwrite a successor", () => {
    for (let older=1;older<30;older++) {
        let base = update(layout.emptyReportState(),"HDMI-A-1",report(800,["clock"]),older);
        for (const newReport of [null,report(1600,[]),report(1600,["timer"])]) {
            let current = update(base,"HDMI-A-1",newReport,older+1);
            for (const staleReport of [null,report(800,["clock"]),report(900,[])]) {
                assert.equal(update(current,"HDMI-A-1",staleReport,older),current);
                assert.equal(update(current,"HDMI-A-1",staleReport,older,true),current);
            }
            current = update(current,"HDMI-A-1",null,older+1,true);
            assert.equal(update(current,"HDMI-A-1",report(1600,[]),older+1),current);
            assert.equal(update(current,"HDMI-A-1",report(800,[]),older),current);
        }
    }
});
