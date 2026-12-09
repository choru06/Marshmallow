// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {load,cases,recipe}=require("./collision_plan_fixture");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/motion.js"),"utf8");
const api=load(source);
const start=source.indexOf("function boundedKineticPlan("),end=source.indexOf("\nfunction ",start+1);
// Previous implementation at ea85ec5a15775cec6fbdb750ffbe4d824bf0d967, including the unused base curve.
const reference=load(source.slice(0,start)+"function boundedKineticPlan(resolved, from, to, velocity, milliseconds, role, lower, upper) {\n    var base = kineticPlan(resolved, from, to, velocity, milliseconds, role);\n    var restitution = bounded(resolved.gestureCollision, 0, 0, 0.8);\n    if (restitution <= 0 || role !== \"settle\" || base.duration === 0\n            || resolved.gestureSpring <= 0 || resolved.curveChoice === \"smooth\" || resolved.curveChoice === \"snappy\"\n            || !Number.isFinite(lower) || !Number.isFinite(upper) || upper - lower < 0.001\n            || from < lower || from > upper || to < lower || to > upper) return base;\n    var span = upper - lower;\n    var lo = (lower - to) / span, hi = (upper - to) / span;\n    var x = (from - to) / span;\n    var v = bounded(velocity * resolved.gestureMomentum * base.duration / (1000 * span), 0, -6, 6);\n    var omega = bounded(10 * resolved.springFrequency * Math.sqrt(resolved.gestureStiffness / resolved.gestureMass), 10, 2.5, 28);\n    var zeta = resolved.gestureSpringModel === \"mechanical\" ? resolved.gestureDampingRatio : 0.25 + resolved.damping * 0.9;\n    zeta = bounded(zeta / Math.sqrt(Math.max(0.25, resolved.gestureSpring)), 0.65, 0.1, 2);\n    var extra = bounded(resolved.gestureNonlinearDamping, 0, 0, 1);\n    var segments = 96, substeps = 8, dt = 1 / (segments * substeps);\n    var samples = [from], collisions = 0;\n    for (var i = 1; i <= segments * substeps; ++i) {\n        // Semi-implicit Euler is stable at this bounded omega*dt. The\n        // collision step reflects only the outward normal and removes energy.\n        v = bounded(v + (-omega * omega * x - 2 * zeta * omega * v - extra * 1.5 * v * Math.abs(v)) * dt, 0, -12, 12);\n        x += v * dt;\n        if (x < lo) {\n            x = Math.min(hi, lo + (lo - x) * restitution);\n            if (v < 0) { v = -v * restitution; collisions++; }\n        } else if (x > hi) {\n            x = Math.max(lo, hi - (x - hi) * restitution);\n            if (v > 0) { v = -v * restitution; collisions++; }\n        }\n        if (i % substeps === 0) {\n            var t = i / (segments * substeps), u = Math.max(0, (t - 0.8) / 0.2);\n            var tail = 1 - u*u*u*(10 + u*(-15 + 6*u));\n            samples.push(i === segments * substeps ? to : bounded(to + x * span * tail, to, lower, upper));\n        }\n    }\n    // Shape-preserving tangents prevent cubic interpolation from tunnelling\n    // through a wall between samples. Impact is resolved at the fixed-step\n    // scale; the display spline smooths the discontinuity within a segment.\n    var secants = [], tangents = [0], points = [], delta = to - from;\n    for (var i = 0; i < segments; ++i) secants[i] = samples[i + 1] - samples[i];\n    tangents[0] = secants[0];\n    for (var i = 1; i < segments; ++i) {\n        var a = secants[i - 1], b = secants[i];\n        tangents[i] = a * b > 0 ? 2 * a * b / (a + b) : 0;\n    }\n    tangents[segments] = 0;\n    for (var i = 0; i < segments; ++i) {\n        var p = (samples[i] - from) / delta, q = (samples[i + 1] - from) / delta;\n        points.push((i + 1 / 3) / segments, p + tangents[i] / (3 * delta),\n            (i + 2 / 3) / segments, q - tangents[i + 1] / (3 * delta),\n            (i + 1) / segments, i === segments - 1 ? 1 : q);\n    }\n    return {from: from, to: to, duration: base.duration, curve: points, collisions: collisions};\n}\n"+source.slice(end));
test("eligible collision plans never calculate or cache a discarded nonlinear curve",()=>{
    const g=load(source),p=recipe(g);
    let gets=0,puts=0;
    const get=g.nonlinearCurves.get,put=g.nonlinearCurves.put;
    g.nonlinearCurves.get=(...args)=>{gets++;return get(...args);};
    g.nonlinearCurves.put=(...args)=>{puts++;return put(...args);};
    const args=[p,20,70,900,400,"settle",0,100];
    const result=g.boundedKineticPlan(...args);
    assert.deepEqual(result,reference.boundedKineticPlan(...args));
    assert.equal(gets,0);assert.equal(puts,0);
    const fallback=g.boundedKineticPlan({...p,gestureCollision:0},20,70,900,400,"settle",0,100);
    assert.deepEqual(fallback,reference.kineticPlan({...p,gestureCollision:0},20,70,900,400,"settle"));
    assert.equal(gets,1);assert.equal(puts,1);
});
test("finite collision and fallback plans preserve every control point",()=>{
    let count=0,collisions=0;
    for(const args of cases(api)){
        const a=api.boundedKineticPlan(...args),b=reference.boundedKineticPlan(...args);
        assert.deepEqual(a,b);
        if(a.collisions!==undefined)collisions++;
        count++;
    }
    assert.equal(count,5000);assert.ok(collisions>1000);
    const p=recipe(api);
    for(const [from,to,velocity,ms,role,lo,hi] of [
        [40,0,-1000,400,"settle",0,50],[0,50,0,0,"settle",0,50],
        [0,0,500,400,"settle",0,50],[0,50,0,NaN,"settle",0,50],
        [0,50,0,400,"exit",0,50],[0,50,0,400,"settle",0,.0001],
        [-1,50,500,400,"settle",0,50],[0,51,500,400,"settle",0,50],
        [0,50,500,400,"settle",Symbol("bad"),50],[0,50,500,400,"settle",0,10n]
    ]){
        const args=[p,from,to,velocity,ms,role,lo,hi];
        assert.deepEqual(api.boundedKineticPlan(...args),reference.boundedKineticPlan(...args));
    }
});
test("nonfinite endpoints and overflowing spans cannot enter collision integration",()=>{
    const p=recipe(api);
    for(const value of [NaN,Infinity,-Infinity,undefined])
        for(const [from,to,lo,hi] of [[value,40,0,100],[40,value,0,100],[value,value,0,100]]){
            const result=api.boundedKineticPlan(p,from,to,500,350,"settle",lo,hi);
            assert.deepEqual(result,api.kineticPlan(p,from,to,500,350,"settle"));
            assert.ok(result.curve.every(Number.isFinite));
        }
    assert.deepEqual(api.boundedKineticPlan(p,0,1,500,350,"settle",-Number.MAX_VALUE,Number.MAX_VALUE),
        api.kineticPlan(p,0,1,500,350,"settle"));
});
