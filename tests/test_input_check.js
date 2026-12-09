// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/InputCheckLogic.js"),"utf8").replace(/^\.pragma library\s*$/m,""),context);
const plain = value => JSON.parse(JSON.stringify(value));

test("only fixed test keys are observed; repeats and unobserved releases do nothing", () => {
    const start=context.fresh();
    assert.equal(context.keyDown(start,"password",false),start);
    assert.equal(context.keyDown(start,"a",true),start);
    assert.equal(context.keyUp(start,"a",false),start);
    const down=context.keyDown(start,"a",false);
    assert.deepEqual(plain(down),{seen:["a"],held:["a"],pointer:[]});
    assert.equal(context.keyDown(down,"a",false),down);
    assert.equal(context.keyUp(down,"a",true),down);
    const up=context.keyUp(down,"a",false);
    assert.deepEqual(plain(up),{seen:["a"],held:[],pointer:[]});
    assert.deepEqual(plain(start),{seen:[],held:[],pointer:[]});
    assert.deepEqual(plain(context.keyDown(up,"a",false).seen),["a"]);
});
test("focus loss clears pressed keys but retains observed results until explicit reset", () => {
    let state=context.keyDown(context.keyDown(context.fresh(),"left",false),"shift",false);
    state=context.observePointer(state,"right-click");
    const released=context.releaseKeys(state);
    assert.deepEqual(plain(released),{seen:["left","shift"],held:[],pointer:["right-click"]});
    assert.equal(context.releaseKeys(released),released);
    assert.equal(context.observePointer(released,"arbitrary"),released);
    assert.equal(context.observePointer(released,"right-click"),released);
    assert.deepEqual(plain(context.fresh()),{seen:[],held:[],pointer:[]});
});
test("wheel directions use angle or pixel deltas without counting a zero or invalid event", () => {
    assert.deepEqual(plain(context.wheelDirections(0,120,0,30)),["wheel-up"]);
    assert.deepEqual(plain(context.wheelDirections(0,0,0,-12)),["wheel-down"]);
    assert.deepEqual(plain(context.wheelDirections(-120,120,0,0)),["wheel-up","wheel-right"]);
    assert.deepEqual(plain(context.wheelDirections(0,0,5,0)),["wheel-left"]);
    assert.deepEqual(plain(context.wheelDirections(0,0,0,0)),[]);
    assert.deepEqual(plain(context.wheelDirections(120,120,-1,-1)),["wheel-down","wheel-right"]);
    assert.deepEqual(plain(context.wheelDirections(120,0,0,-1)),["wheel-down","wheel-left"]);
    assert.deepEqual(plain(context.wheelDirections(NaN,120,0,0)),[]);
});

test("observations contain no sequence information; fixed target order is independent of input order", () => {
    let state=context.keyDown(context.keyDown(context.fresh(),"space",false),"a",false);
    state=context.observePointer(context.observePointer(state,"wheel-right"),"left-click");
    assert.deepEqual(plain(state),{seen:["a","space"],held:["a","space"],pointer:["left-click","wheel-right"]});
    assert.deepEqual(plain(context.releaseKeys(state)),{seen:["a","space"],held:[],pointer:["left-click","wheel-right"]});
});

test("navigation keys and mouse side buttons are fixed, local test targets", () => {
    let state=context.fresh();
    for (const id of ["page-down","end","delete","page-up","home"]) {
        state=context.keyDown(state,id,false);
        assert.ok(state.held.includes(id));
        state=context.keyUp(state,id,false);
    }
    assert.deepEqual(plain(state.seen),["delete","home","end","page-up","page-down"]);
    assert.deepEqual(plain(state.held),[]);
    for (const id of ["tab","escape","f1","b"]) assert.equal(context.keyDown(state,id,false),state);
    state=context.observePointer(context.observePointer(state,"forward-click"),"back-click");
    assert.deepEqual(plain(state.pointer),["back-click","forward-click"]);
    assert.equal(context.observePointer(state,"back-click"),state);
    assert.equal(context.keys.length,16);
    assert.equal(context.pointer.length,10);
});

test("extended keyboard groups remain explicitly selected and retain fixed-order observations", () => {
    let state=context.fresh();
    assert.equal(context.keyDown(state,"z",false),state);
    assert.equal(context.keyDown(state,"z",false,"numbers"),state);
    state=context.keyDown(state,"z",false,"letters");
    state=context.keyUp(state,"z",false);
    state=context.keyDown(state,"b",false,"letters");
    state=context.releaseKeys(state);
    state=context.keyDown(state,"num-0",false,"numbers");
    state=context.keyUp(state,"num-0",false);
    state=context.keyDown(state,"0",false,"numbers");
    state=context.keyDown(state,"f12",false,"functions");
    assert.deepEqual(plain(state.seen),["b","z","0","num-0","f12"]);
    assert.deepEqual(plain(state.held),["0","f12"]);
    assert.equal(context.keyDown(state,"escape",false,"functions"),state);
    assert.equal(context.keyDown(state,"tab",false,"functions"),state);
    assert.equal(context.keyDown(state,"a",false,"invalid"),state);
    assert.equal(context.keyTargets("letters").length,26);
    assert.equal(context.keyTargets("numbers").length,20);
    assert.equal(context.keyTargets("functions").length,12);
    assert.equal(context.keyTargets("basic").length,16);
    assert.equal(context.keyTargets("invalid").length,0);
    assert.equal(context.seenCount(state,"letters"),2);
    assert.equal(context.seenCount(state,"numbers"),2);
    assert.equal(context.seenCount(state,"functions"),1);
});
test("double click observation is fixed and does not add duplicate results", () => {
    const state=context.observePointer(context.fresh(),"double-click");
    assert.deepEqual(plain(state.pointer),["double-click"]);
    assert.equal(context.observePointer(state,"double-click"),state);
    assert.deepEqual(plain(context.fresh().pointer),[]);
});

test("support summary contains only fixed group counts, not input identities", () => {
    let state=context.keyDown(context.fresh(),"z",false,"letters");
    state=context.keyUp(state,"z",false);
    state=context.keyDown(state,"a",false,"letters");
    state=context.keyDown(state,"num-7",false,"numbers");
    state=context.observePointer(state,"double-click");
    assert.deepEqual(plain(context.summaryCounts(state)), {
        basic:{seen:1,total:16}, letters:{seen:2,total:26}, numbers:{seen:1,total:20},
        functions:{seen:0,total:12}, keyboard:{seen:3,total:73}, pointer:{seen:1,total:10}
    });
    assert.deepEqual(plain(context.summaryCounts(context.fresh()).keyboard),{seen:0,total:73});
    const report=JSON.stringify(context.summaryCounts(state));
    for(const secret of ["num-7","double-click","held","\"z\""]) assert.ok(!report.includes(secret));
});

test("diagonal pointer event publishes one bounded state and repeat keeps identity", () => {
    const original=context.fresh();
    const next=context.observePointers(original,["wheel-right","wheel-up","wheel-up","unknown"]);
    assert.deepEqual(plain(next.pointer),["wheel-up","wheel-right"]);
    assert.equal(next.seen,original.seen);
    assert.equal(next.held,original.held);
    assert.equal(context.observePointers(next,["wheel-right","wheel-up"]),next);
    assert.deepEqual(plain(context.coverage(next)),{keys:0,pointer:2/10,keySeen:0,keyTotal:16});
    assert.deepEqual(plain(context.coverage(original)),{keys:0,pointer:0,keySeen:0,keyTotal:16});
});
test("contact is bound to the current explicitly armed test generation", () => {
    for(const started of [-1,0,1,2,2147483647,NaN,Infinity])
        for(const current of [0,1,2,2147483647])
            for(const testing of [false,true])
                for(const same of [false,true])
                    assert.equal(context.contactValid(started,current,testing,same),
                        testing&&same&&Number.isSafeInteger(started)&&started>=0&&started===current);
});

test("coverage tracks the selected keyboard group and remains bounded across all groups", () => {
    let state=context.fresh();
    const groups=["basic","letters","numbers","functions"];
    const check=()=>{
        for(const group of groups) {
            const targets=context.keyTargets(group);
            const observed=targets.filter(key=>state.seen.includes(key)).length;
            const result=context.coverage(state,group);
            assert.equal(result.keys,observed/targets.length);
            assert.equal(result.keySeen,observed);
            assert.equal(result.keyTotal,targets.length);
            assert.ok(result.keys>=0&&result.keys<=1);
            assert.equal(result.pointer,state.pointer.length/context.pointer.length);
        }
    };
    check();
    for(const group of ["letters","numbers","functions","basic"])
        for(const key of context.keyTargets(group)) {
            state=context.keyDown(state,key,false,group);
            state=context.keyUp(state,key,false);
            check();
        }
    assert.equal(state.seen.length,73);
    for(const group of groups) assert.equal(context.coverage(state,group).keys,1);
    assert.equal(context.coverage(state,"missing").keys,0);
    assert.equal(context.coverage(state,"missing").keyTotal,0);
});
