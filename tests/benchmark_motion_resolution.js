// SPDX-License-Identifier: MIT
// node tests/benchmark_motion_resolution.js /tmp/motion-baseline.js
const fs = require("node:fs"), path = require("node:path");
const assert = require("node:assert/strict");
const {performance} = require("node:perf_hooks");
const load = source => new Function(source.replace(/^\s*\.pragma library\s*$/m, "")
    + "\nreturn {resolve,channels};")();
const base = load(fs.readFileSync(process.argv[2], "utf8"));
const candidate = load(fs.readFileSync(path.join(__dirname,"../companion-shell/motion.js"),"utf8"));
const timeline = {curve:"timeline",timelineCount:8,timelineXMode:"independent",
    timelineYMode:"independent",timelineOpacityMode:"independent",
    timelineScaleMode:"independent",timelineRotationMode:"independent"};
const fixtures = [["plain-default",{},false],["plain-timeline",timeline,false],
    ["getter-timeline",timeline,true]];
const summarize = raw => {
    const values = raw.slice().sort((a,b)=>a-b);
    return Object.fromEntries([.5,.95,.99].map(p=>["p"+Math.round(p*100),
        values[Math.ceil(p*values.length)-1]]));
};
let sink=0;
const results=[];
for (const [name,options,wrap] of fixtures) {
    const input=wrap?{get motionOverrides(){return {...options}}}:{motionOverrides:options};
    for (const channel of base.channels)
        assert.deepEqual(base.resolve(input,channel),candidate.resolve(input,channel));
    const raw={baseline:[],candidate:[]};
    function run(api) {
        const start=performance.now();
        for(let i=0;i<25;i++) for(const channel of api.channels)
            sink+=api.resolve(input,channel).curves.enter.points.length;
        return (performance.now()-start)/25;
    }
    for(let i=-6;i<101;i++) {
        for(const [key,api] of i%2===0?[["baseline",base],["candidate",candidate]]:
                                      [["candidate",candidate],["baseline",base]]) {
            const value=run(api);
            if(i>=0)raw[key].push(value);
        }
    }
    results.push({name,raw,summary:{baseline:summarize(raw.baseline),candidate:summarize(raw.candidate)}});
}
console.log(JSON.stringify({node:process.version,units:"ms per six-channel batch iteration",
    samples:101,sink,results},null,2));
