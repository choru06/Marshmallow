// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const logic = require("./qml_js_loader")("PowerPolicy.js");
const fresh = overrides => Object.assign({enabled:true, active:true, control:true, epoch:1, busy:false,
    battery:{present:true,plugged:true,percent:80}, profiles:["balanced","power-saver"], profile:"balanced"},overrides);
const plain = v => JSON.parse(JSON.stringify(v));
const state = (input, prior=null) => logic.step(prior,input);
test("initial observation and unchanged readings never write", () => {
    const first=state(fresh());
    assert.equal(first.target,"");
    assert.deepEqual(plain(first.baseline),{epoch:1,plugged:true});
    assert.equal(state(fresh({profile:"power-saver"}),first.baseline).target,"");
});
test("real power changes select only supported power-saver or balanced", () => {
    const first=state(fresh());
    const second=state(fresh({battery:{present:true,plugged:false,percent:79}}),first.baseline);
    assert.equal(second.target,"power-saver");
    const third=state(fresh({profile:"power-saver"}),second.baseline);
    assert.equal(third.target,"balanced");
    assert.equal(state(fresh({profile:"balanced"}),third.baseline).target,"");
});
test("a manual override is respected until another physical power change", () => {
    const first=state(fresh());
    const second=state(fresh({profile:"power-saver"}),first.baseline);
    assert.equal(second.target,"");
    const third=state(fresh({battery:{present:true,plugged:false,percent:80},profile:"power-saver"}),second.baseline);
    assert.equal(third.target,"");
    assert.equal(state(fresh({battery:{present:true,plugged:false,percent:70},profile:"balanced"}),third.baseline).target,"");
});
test("missing telemetry, disabled policy, inactive login and epoch changes reset baseline", () => {
    const first=state(fresh());
    for(const bad of [{battery:null},{battery:undefined},{battery:{present:true,plugged:"false",percent:80}},
        {battery:{present:true,plugged:false,percent:NaN}},{active:false},{control:false},{enabled:false},{profiles:[]},{profile:"unknown"}]){
        const lost=state(fresh(bad),first.baseline);
        assert.equal(lost.baseline,null);
        assert.equal(lost.target,"");
        assert.equal(state(fresh({battery:{present:true,plugged:false,percent:80}}),lost.baseline).target,"");
    }
    assert.equal(state(fresh({epoch:2,battery:{present:true,plugged:false,percent:80}}),first.baseline).target,"");
});
test("busy or unsupported target consumes transition instead of queuing a write", () => {
    const first=state(fresh());
    const battery={present:true,plugged:false,percent:80};
    for(const blocked of [{busy:true},{profiles:["balanced"]}]){
        const second=state(fresh({battery,...blocked}),first.baseline);
        assert.equal(second.target,"");
        assert.equal(second.skipped,true);
        assert.equal(state(fresh({battery}),second.baseline).target,"");
    }
});
test("rapid repeat and unknown epoch cannot generate writes", () => {
    const first=state(fresh());
    const battery={present:true,plugged:false,percent:80};
    const second=state(fresh({battery}),first.baseline);
    assert.equal(state(fresh({battery}),second.baseline).target,"");
    assert.equal(state(fresh({epoch:0,battery}),first.baseline).target,"");
});
