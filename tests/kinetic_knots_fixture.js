// SPDX-License-Identifier: MIT
function load(source,MathClass=Math){
    return new Function("Math",source.replace(/^\.pragma library\s*/m,"")
        +"\nreturn {kineticCurve,kineticPlan,sampleKinetic,resolve,bases,desserts,channels};")(MathClass);
}
function random(seed=30821){
    return ()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
}
function args(rnd){return [rnd()*8-2,rnd()*3,rnd(),rnd()*1.5+.5];}
module.exports={load,random,args};
