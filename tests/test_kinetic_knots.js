// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {load,random,args}=require("./kinetic_knots_fixture");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/motion.js"),"utf8");
const api=load(source);
const start=source.indexOf("function kineticCurve("),end=source.indexOf("\n// Input velocity",start);
// Original solver at da4bce187ead90236a5bd12cf4e152bbd63aafb8; keep all other motion logic identical.
const reference=load(source.slice(0,start)+"function kineticCurve(initialSlope, rebound, damping, frequency) {\n    var slope = bounded(initialSlope, 0, -1.5, 5);\n    rebound = bounded(rebound, 0, 0, 3);\n    damping = bounded(damping, 0.35, 0, 1);\n    frequency = bounded(frequency, 1, 0.5, 2);\n    if (rebound === 0) {\n        // Monotone Hermite for exits and zero-elasticity recipes.\n        return [1 / 3, Math.max(0, Math.min(3, slope)) / 3, 2 / 3, 1, 1, 1];\n    }\n    // At the house/marshmallow detent the first peak is ~12.6% above rest.\n    // The blend keeps lighter recipes gentle and tends to zero with elasticity.\n    var weight = 1 - Math.pow(1 - Math.min(1, rebound), 9);\n    var decay = 4.3 + 4 * damping;\n    var omega = Math.min(19, (5 + 5 * Math.sqrt(rebound)) * frequency);\n    var b = (decay - slope) / omega;\n    function sample(t) {\n        var c = Math.cos(omega * t), s = Math.sin(omega * t);\n        var exponential = Math.exp(-decay * t);\n        var residual = exponential * (c + b * s);\n        var derivative = exponential * (-omega * s + b * omega * c) - decay * residual;\n        var u = Math.max(0, (t - 0.8) / 0.2);\n        // Quintic smootherstep has zero first AND second derivatives at\n        // both ends of the taper, avoiding an acceleration kink at 80%.\n        var tail = 1 - u * u * u * (10 + u * (-15 + 6 * u));\n        var tailDerivative = -30 * u * u * (1 - u) * (1 - u) / 0.2;\n        // The zero-bounce limit is monotone even for reversed or excessively\n        // fast input. Blend its clamped tangent continuously into the true\n        // signed spring tangent, rather than jumping at bounce=0.\n        var monotoneSlope = Math.max(0, Math.min(3, slope));\n        var monotone = t * t * (3 - 2 * t) + monotoneSlope * t * (1 - t) * (1 - t);\n        var monotoneDerivative = 6 * t * (1 - t) + monotoneSlope * (1 - 4 * t + 3 * t * t);\n        return [monotone * (1 - weight) + (1 - residual * tail) * weight,\n                monotoneDerivative * (1 - weight) + (-derivative * tail - residual * tailDerivative) * weight];\n    }\n    var points = [];\n    var segments = 24;\n    for (var i = 0; i < segments; ++i) {\n        var a = i / segments, z = (i + 1) / segments;\n        var left = sample(a), right = sample(z);\n        var h = (z - a) / 3;\n        // x is linear in each segment; y control tangents preserve C1.\n        points.push(a + h, left[0] + h * left[1], z - h,\n                    i === segments - 1 ? 1 : right[0] - h * right[1],\n                    z, i === segments - 1 ? 1 : right[0]);\n    }\n    return points;\n}\n"+source.slice(end));
test("one sample per Hermite knot eliminates repeated trigonometric work",()=>{
    let count=0;
    const measured=Object.create(Math);
    for(const key of ["cos","sin","exp"])measured[key]=(...args)=>{++count;return Math[key](...args);};
    const g=load(source,measured);
    assert.deepEqual(g.kineticCurve(1,.7,.35,1.2),reference.kineticCurve(1,.7,.35,1.2));
    assert.equal(count,75);
    count=0;g.kineticCurve(1,0,.35,1.2);assert.equal(count,0);
});
test("kinetic Hermite controls preserve every finite and bounded parameter case",()=>{
    let n=0;
    for(const slope of [-100,-1.5,-1,0,.1,1,3,5,20,NaN,Infinity])
    for(const rebound of [-1,0,.01,.1,.5,1,2,3,10,NaN])
    for(const damping of [-1,0,.1,.35,.65,1,3,NaN])
    for(const freq of [-1,.5,1,1.7,2,5,NaN]){
        assert.deepEqual(api.kineticCurve(slope,rebound,damping,freq),reference.kineticCurve(slope,rebound,damping,freq));n++;
    }
    assert.equal(n,6160);
    const rnd=random();
    for(let i=0;i<25000;i++){
        const p=args(rnd);assert.deepEqual(api.kineticCurve(...p),reference.kineticCurve(...p));
    }
});
test("all shipped recipes and channels preserve release plans and samples",()=>{
    for(const base of api.bases)for(const dessert of api.desserts)for(const channel of api.channels){
        const settings={motionBase:base.id,motionDessert:dessert.id};
        const resolved=api.resolve(settings,channel);
        for(const [from,to,velocity,duration,role] of [[0,100,800,350,"settle"],[100,0,400,300,"settle"],[30,90,-500,200,"exit"],[0,0,100,100,"settle"]]){
            const a=api.kineticPlan(resolved,from,to,velocity,duration,role),b=reference.kineticPlan(resolved,from,to,velocity,duration,role);
            assert.deepEqual(a,b);
            for(const phase of [0,.125,.5,.8,.999,1])assert.equal(api.sampleKinetic(a.curve,phase),reference.sampleKinetic(b.curve,phase));
        }
    }
});
