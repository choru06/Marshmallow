// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const load = require("./qml_js_loader.js");
const { estimate, displayBytes } = load("TextureMath.js");

test("uncompressed base and complete mip chain include exact odd-sized and rectangular levels", () => {
    for (const [w,h,c,b,m,n,base,one,total,levels] of [
        [4096,4096,4,8,false,1,67108864,67108864,67108864,1],
        [4096,4096,4,8,true,1,67108864,89478484,89478484,13],
        [2048,2048,4,16,false,4,33554432,33554432,134217728,1],
        [3,5,3,8,true,2,45,54,108,3],
        [1,8,1,32,true,1,32,60,60,4],
        [1,1,2,16,true,6,4,4,24,1],
        [10000000,10000000,4,32,false,1,1600000000000000,1600000000000000,1600000000000000,1]
    ]) {
        const r = estimate(w,h,c,b,m,n);
        assert.equal(r.baseBytes,base);
        assert.equal(r.textureBytes,one);
        assert.equal(r.totalBytes,total);
        assert.equal(r.levels,levels);
    }
});
test("invalid and unsafe totals are not displayed as estimates", () => {
    for (const args of [[0,1,4,8,false,1],[1.5,1,4,8,false,1],[10000001,1,4,8,false,1],
        [1,1,5,8,false,1],[1,1,4,10,false,1],[1,1,4,8,"true",1],
        [1,1,4,8,false,0],[1,1,4,8,false,1001],[1,1,4,8,false,1.5],
        [10000000,10000000,4,32,true,1000],["1",1,4,8,false,1]])
        assert.equal(estimate(...args),null);
});
test("readable binary units retain byte boundaries", () => {
    for (const [n,label] of [[0,"0 B"],[1,"1 B"],[1023,"1023 B"],[1024,"1 KiB"],
        [1048575,"1 MiB"],[67108864,"64 MiB"],[89478484,"85.33 MiB"],
        [1073741824,"1 GiB"],[Number.MAX_SAFE_INTEGER,"8 PiB"],[-1,""],[NaN,""]])
        assert.equal(displayBytes(n),label);
});
