// SPDX-License-Identifier: MIT
function load(source){
    return new Function(source.replace(/^\.pragma library\s*/m,"")
        +"\nreturn {resolve,boundedKineticPlan,kineticPlan,samplePlan,samplePlanVelocity,nonlinearCurves};")();
}
function* cases(api){
    let seed=88831;
    const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
    for(let i=0;i<5000;i++){
        const lo=-rnd()*500,hi=rnd()*500+.01,from=lo+rnd()*(hi-lo),to=lo+rnd()*(hi-lo),velocity=rnd()*8000-4000,ms=rnd()*1600;
        const p=api.resolve({motionOverrides:{gestureCollision:i%4?rnd()*.8:0,gestureSpringModel:i%3?"mechanical":"legacy",
            gestureNonlinearDamping:i%2?rnd():0,gestureDampingRatio:.1+rnd()*1.5,gestureSpring:rnd()*2,curve:i%7?"physics":"smooth"}},"sheet");
        yield [p,from,to,velocity,ms,i%9?"settle":"exit",lo,hi];
    }
}
function recipe(api){return api.resolve({motionOverrides:{gestureCollision:.6,gestureSpringModel:"mechanical",
    gestureNonlinearDamping:.5,gestureDampingRatio:.3,gestureSpring:1.5}},"sheet");}
module.exports={load,cases,recipe};
