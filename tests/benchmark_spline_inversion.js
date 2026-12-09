// SPDX-License-Identifier: MIT
// git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/motion.js >/tmp/motion-old.js
// node tests/benchmark_spline_inversion.js /tmp/motion-old.js
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const {load, corpus} = require("./spline_inversion_fixture");
if (!process.argv[2]) throw new Error("Supply baseline motion.js path");
const before = load(fs.readFileSync(process.argv[2], "utf8"));
const after = load(fs.readFileSync(path.join(__dirname,"../companion-shell/motion.js"), "utf8"));
const {curves} = corpus(after);
function measure(api, arr) {
    let sum = 0;
    const t = Date.now();
    for (let k = 0; k < 60; ++k)
        for (let i = 0; i < arr.length; ++i)
            sum += api.splineSlope(arr[i], ((i*13+k*7)%997)/997);
    return {ms: Date.now()-t, sum};
}
for (const [name, arr] of [["multi-segment",curves.filter(p=>p.length>6)],
        ["mixed cubic",curves.slice(9,1009)]]) {
    measure(before,arr); measure(after,arr);
    const pairs = [];
    for (let i=0;i<7;++i) {
        let a,b;
        if(i%2) { b=measure(after,arr); a=measure(before,arr); }
        else { a=measure(before,arr); b=measure(after,arr); }
        assert.equal(a.sum,b.sum);
        pairs.push([a.ms,b.ms]);
    }
    console.log(JSON.stringify({name,calls:60*arr.length,pairs}));
}
