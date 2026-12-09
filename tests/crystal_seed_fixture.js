// SPDX-License-Identifier: MIT
function load(source,math=Math){
    return new Function("Math",source.replace(/^\.pragma library\s*/m,"")
        +"\nreturn {crystals,vertices,paintPlan,paintPlans,buildCrystals,paintPlanStride,seedCount:()=>typeof seedValues==='undefined'?0:seedValues.filter(Boolean).length};")(math);
}
function flat(plan){return Array.from({length:plan.length},(_,i)=>plan.at(i));}
function* geometries(){
    for(const w of [0,32,48,100,260.25,420,1920,7680])
    for(const h of [0,24,48,72.5,150,1080])
    for(const r of [-1,0,4,24,64,4000])
    for(const d of [false,true])for(const f of [false,true])yield [w,h,r,d,f];
    let seed=710;
    const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
    for(let i=0;i<5000;i++)yield [32+rnd()*8000,24+rnd()*4000,rnd()*400,rnd()>.5,rnd()>.5];
}
module.exports={load,flat,geometries};
