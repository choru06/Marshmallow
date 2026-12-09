// SPDX-License-Identifier: MIT
// Deterministic corpus shared by the regression and A/B benchmark.
function load(source) {
    return new Function(source.replace(/^\.pragma library\s*/m, "") +
        "\nreturn {splineSlope, shapePreservingCurve};")();
}
function corpus(api) {
    let seed = 0x6d2b79f5;
    const rand = () => {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        return seed / 4294967296;
    };
    const curves = [[1/3,.15,2/3,.9,1,1], [0,0,0,1,1,1],
        [1,0,0,1,1,1], [.9,2,.1,-1,1,1], [.1,1,.9,0,1,1],
        [-1,1,2,1,1,1], [.1,.4,.2,.6,.3,.8,.4,.9,.9,1.4,1,1],
        [], [.3,0,.7,1,0,1]];
    for (let i = 0; i < 3000; ++i) {
        const a = rand(), b = rand();
        curves.push([Math.min(a,b),rand()*4-1.5,Math.max(a,b),rand()*4-1.5,1,1]);
        if (i % 3 === 0) curves.push([a,rand()*4-1.5,b,rand()*4-1.5,1,1]);
        if (i % 5 === 0) curves.push(api.shapePreservingCurve([.15,rand(),.55,rand(),.85,rand()]));
    }
    return {curves, rand};
}
module.exports = {load, corpus};
