// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");

function reference(api, args) {
    return api.crystals(...args).flatMap(c => [c.x,c.y,c.size,c.light,c.facet?1:0,
        ...(c.facet ? api.vertices(c).flat() : Array(8).fill(0))]);
}

test("paint plans exactly preserve crystal geometry, vertices and order", () => {
    const api = load("mallow-kit/CrystalFinish.js");
    for (const w of [0,32,48,100,260.25,420,1920,7680])
        for (const h of [0,24,48,72.5,150,1080])
            for (const r of [-1,0,4,24,64,4000])
                for (const detailed of [false,true])
                    for (const frost of [false,true]) {
                        const args = [w,h,r,detailed,frost];
                        const plan = api.paintPlan(...args);
                        assert.deepEqual(Array.from({length:plan.length}, (_,i)=>plan.at(i)), Array.from(reference(api,args)));
                    }
    for (const bad of [NaN,Infinity,undefined])
        assert.equal(api.paintPlan(bad,150,24,true,false).length,0);
});

test("stable geometry reuses an immutable plan and LRU is bounded", () => {
    const api = load("mallow-kit/CrystalFinish.js");
    const args = [420,150,24,true,true];
    const first = api.paintPlan(...args);
    assert.equal(api.paintPlan(...args),first);
    assert.ok(Object.isFrozen(first));
    assert.equal(first.length % api.paintPlanStride,0);
    assert.ok(first.length <= 112 * api.paintPlanStride);
    const value = first.at(0);
    assert.equal(Reflect.set(first,"at",()=>-100),false);
    assert.equal(Reflect.set(first,"length",0),false);
    assert.equal(first.at(0),value);
    assert.equal(first.at(first.length),undefined);
    for(let i=0;i<31;i++) api.paintPlan(500+i,150,24,true,true);
    assert.equal(api.paintPlan(...args),first); // touch MRU before eviction
    api.paintPlan(999,150,24,true,true);
    assert.equal(api.paintPlan(...args),first);
    for(let i=0;i<32;i++) api.paintPlan(600+i,150,24,true,true);
    assert.notEqual(api.paintPlan(...args),first);
    assert.equal(api.paintPlans.size,32);
});

test("production crystal paint emits exactly the reference drawing operations", () => {
    const fs = require("node:fs");
    const path = require("node:path");
    const source = fs.readFileSync(path.join(__dirname,"../companion-shell/mallow-kit/MaterialDecoration.qml"),"utf8");
    const body = source.match(/        function crystalEdge\(strength, frost\) \{[\s\S]*?\n        \}/)[0];
    const render = new Function("Crystal","w","h","r","finish","accent","white","dark","p","mix","alpha","ellipse","strength","frost",
        body + "\ncrystalEdge(strength,frost);");
    const api = load("mallow-kit/CrystalFinish.js");
    function expected(w,h,r,detailed,dark,strength,frost) {
        const ops=[];
        if (!(strength>0)) return ops;
        const body = ["accent","white",dark?0.52:0.30];
        for(const c of api.crystals(w,h,r,detailed,frost)) {
            if(!c.facet) {
                const d=c.size*1.25;
                ops.push(["ellipse",c.x-d/2,c.y-d/2,d,d,["white",strength*c.light*0.40]]);
                continue;
            }
            const v=api.vertices(c), opacity=strength*c.light;
            ops.push(["fillStyle",[body,(dark?0.46:0.32)*opacity]], ["beginPath"], ["moveTo",...v[0]]);
            for(let j=1;j<4;j++) ops.push(["lineTo",...v[j]]);
            ops.push(["closePath"],["fill"]);
            const upper=v[1][1]<v[3][1]?v[1]:v[3];
            ops.push(["fillStyle",["white",(frost?0.66:0.78)*opacity]], ["beginPath"], ["moveTo",...v[0]],
                ["lineTo",...upper],["lineTo",...v[2]],["closePath"],["fill"]);
        }
        return ops;
    }
    for(const [w,h,r] of [[32,24,12],[48,72.5,4],[260.25,150,24],[1920,1080,32],[7680,4320,64]])
        for(const detailed of [false,true]) for(const dark of [false,true])
            for(const strength of [0,.25,1]) for(const frost of [false,true]) {
                const ops=[];
                const painter=new Proxy({}, {get:(_,key)=>(...args)=>ops.push([key,...args]),
                    set:(_,key,value)=>(ops.push([key,value]),true)});
                render(api,w,h,r,{detailed},"accent","white",dark,painter,(...a)=>a,(...a)=>a,
                    (...a)=>ops.push(["ellipse",...a]),strength,frost);
                assert.deepEqual(ops,expected(w,h,r,detailed,dark,strength,frost));
            }
});
