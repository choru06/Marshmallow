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

test("block compression charges partial blocks and every mip tail exactly",()=>{
    const M=load("TextureMath.js");
    for (const [id,w,h,mips,count,base,total,levels] of [
        ["bc1",4096,4096,true,1,8388608,11184824,13],
        ["bc7",4096,4096,false,1,16777216,16777216,1],
        ["bc1",5,7,true,2,32,96,3],
        ["astc-6x6",5,7,true,1,32,64,3],
        ["astc-12x12",1,1,true,1,16,16,1]
    ]) {
        const result=M.estimateBlock(w,h,id,mips,count);
        assert.equal(result.baseBytes,base); assert.equal(result.totalBytes,total); assert.equal(result.levels,levels);
    }
    for (const bad of [[0,1,"bc1",true,1],[1,1,"bc8",false,1],[1,1,"astc-7x7",false,1],
        [1,1,"bc7","true",1],[1,1,"bc7",true,0],[10000000,10000000,"bc7",true,1000]])
        assert.equal(M.estimateBlock(...bad),null);
});
test("all specified block footprints match an independent integer reference",()=>{
    const M=load("TextureMath.js");
    const formats=[...["bc1","bc4"].map(id=>[id,4,4,8]),...["bc2","bc3","bc5","bc6h","bc7"].map(id=>[id,4,4,16]),
        ...[[4,4],[5,4],[5,5],[6,5],[6,6],[8,5],[8,6],[8,8],[10,5],[10,6],[10,8],[10,10],[12,10],[12,12]].map(([w,h])=>["astc-"+w+"x"+h,w,h,16])];
    assert.equal(M.blockFormats.length,formats.length);
    for (const [id,bw,bh,bytes] of formats)
    for (let w=1;w<=33;w++) for (let h=1;h<=33;h++) for (const mipmaps of [false,true]) {
        let x=BigInt(w),y=BigInt(h),total=0n,levels=0;
        do {
            total+=((x+BigInt(bw)-1n)/BigInt(bw))*((y+BigInt(bh)-1n)/BigInt(bh))*BigInt(bytes);
            levels++;
            if (!mipmaps || (x===1n&&y===1n)) break;
            x=x>1n?x/2n:1n; y=y>1n?y/2n:1n;
        } while(true);
        const result=M.estimateBlock(w,h,id,mipmaps,3);
        assert.equal(BigInt(result.totalBytes),total*3n);
        assert.equal(result.levels,levels);
    }
});
