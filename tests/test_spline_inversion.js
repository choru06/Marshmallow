// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const {load, corpus} = require("./spline_inversion_fixture");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/motion.js"), "utf8");
const api = load(source);

// Original 32-step solver from 16a4d8c568bd56edc8df0052e80f53591b2b710f, retained as an independent oracle.
function bounded(value, fallback, low, high) {
    return typeof value === "number" && Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : fallback;
}
function referenceSlope(points, phase) {
    if (!Array.isArray(points) || !points.length || points.length % 6 !== 0
            || !Number.isFinite(phase) || phase >= 1) return 0;
    var x = Math.max(0, phase);
    var i = 0;
    while (i + 6 < points.length && x >= points[i + 4]) i += 6;
    var ax = i === 0 ? 0 : points[i - 2], ay = i === 0 ? 0 : points[i - 1];
    var bx = points[i], by = points[i + 1], cx = points[i + 2], cy = points[i + 3];
    var dx = points[i + 4], dy = points[i + 5];
    if (![ax, ay, bx, by, cx, cy, dx, dy].every(Number.isFinite) || dx <= ax) return 0;
    function at(t, a, b, c, d) {
        var u = 1 - t;
        return u*u*u*a + 3*u*u*t*b + 3*u*t*t*c + t*t*t*d;
    }
    function derivative(t, a, b, c, d) {
        var u = 1 - t;
        return 3 * (u*u*(b-a) + 2*u*t*(c-b) + t*t*(d-c));
    }
    var lo = 0, hi = 1;
    for (var j = 0; j < 32; j++) {
        var mid = (lo + hi) / 2;
        if (at(mid, ax, bx, cx, dx) < x) lo = mid;
        else hi = mid;
    }
    var t = Math.max(0.000001, Math.min(0.999999, (lo + hi) / 2));
    var vx = derivative(t, ax, bx, cx, dx), vy = derivative(t, ay, by, cy, dy);
    return bounded(vy / Math.max(1e-12, vx), 0, -32, 32);
}

test("verified Newton cells reproduce the original slope bit for bit", () => {
    const {curves, rand} = corpus(api);
    let count = 0;
    for (const p of curves) {
        for (const x of [0,1,-.1,NaN,Infinity,1e-15,.000001,.01,.1,.15,.3,.5,.55,.85,
                .999999,1-1e-15,rand(),rand(),rand(),rand()]) {
            assert.equal(api.splineSlope(p,x), referenceSlope(p,x), JSON.stringify({p,x}));
            ++count;
        }
    }
    assert.equal(count, 92180);
});

test("dyadic boundaries, tiny spans and invalid controls retain the tie rule", () => {
    for (const p of [[1/3,0,2/3,1,1,1],[.05,-.3,.95,1.3,1,1],
            [.003,.1,.006,.2,.01,.3,.2,.4,.7,.8,1,1],
            [.1,0,.2,1,.3,.5,.300001,.4,.300002,.6,.300003,.7],
            [NaN,0,.7,1,1,1],[.1,0,Infinity,1,1,1],null,[1,2]]) {
        for (const x of [0, 1/4294967296, .25, .5, .75, .01, .3, .300001, .300003, 1-1/4294967296])
            assert.equal(api.splineSlope(p,x), referenceSlope(p,x));
    }
});

test("well-conditioned inversion skips the 32 Bernstein evaluations; flat X does not", () => {
    const marker = "function at(t, a, b, c, d) {";
    assert.equal(source.split(marker).length, 2);
    let evaluations = 0;
    const counted = new Function("tick", source.replace(/^\.pragma library\s*/m, "")
        .replace(marker, marker + " tick();") + "\nreturn splineSlope;")(() => ++evaluations);
    const regular = [1/3,.15,2/3,.9,1,1];
    assert.equal(counted(regular,.37), referenceSlope(regular,.37));
    assert.ok(evaluations <= 2, "expected at most two cell-boundary checks; got " + evaluations);
    evaluations = 0;
    const flat = [0,0,0,1,1,1];
    assert.equal(counted(flat,.001), referenceSlope(flat,.001));
    assert.equal(evaluations,32);
});
