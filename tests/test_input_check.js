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
    assert.equal(context.pointer.length,9);
});

test("diagonal pointer event publishes one bounded state and repeat keeps identity", () => {
    const original=context.fresh();
    const next=context.observePointers(original,["wheel-right","wheel-up","wheel-up","unknown"]);
    assert.deepEqual(plain(next.pointer),["wheel-up","wheel-right"]);
    assert.equal(next.seen,original.seen);
    assert.equal(next.held,original.held);
    assert.equal(context.observePointers(next,["wheel-right","wheel-up"]),next);
    assert.deepEqual(plain(context.coverage(next)),{keys:0,pointer:2/9});
    assert.deepEqual(plain(context.coverage(original)),{keys:0,pointer:0});
});
test("contact is bound to the current explicitly armed test generation", () => {
    for(const started of [-1,0,1,2,2147483647,NaN,Infinity])
        for(const current of [0,1,2,2147483647])
            for(const testing of [false,true])
                for(const same of [false,true])
                    assert.equal(context.contactValid(started,current,testing,same),
                        testing&&same&&Number.isSafeInteger(started)&&started>=0&&started===current);
});
