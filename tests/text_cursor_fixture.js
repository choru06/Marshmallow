// SPDX-License-Identifier: MIT
function load(source) {
    return new Function(source.replace(/^\.pragma library\s*/m,"")+"\nreturn {scan,utf8Bytes};")();
}
const parts=["👨‍👩‍👧‍👦","한글","한","क्‍ष","é","🇰🇷","\r\n","\u0085","\uFEFF","\u2000",
    "\ud800","\udfff","😀","ภาษาไทย","\u200d","\u0301","A","\u00a0"," "];
function samples() {
    let seed=39;
    const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
    const results=[];
    for(let i=0;i<15000;i++){
        let s="";
        for(let j=0;j<i%40;j++)s+=j%3?parts[Math.floor(rand()*parts.length)]:String.fromCodePoint(Math.floor(rand()*0x110000));
        results.push(s);
    }
    return results;
}
module.exports={load,samples};
