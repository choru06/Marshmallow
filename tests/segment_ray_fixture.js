// SPDX-License-Identifier: MIT
function load(source,tick){
    source=source.replace(/^\.pragma library\s*/m,"");
    if(tick)source=source.replace("function capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,dx,dy) {",
        "function capsuleFits(cx,cy,width,height,pillWidth,pillHeight,sx,fit,dx,dy) { tick();");
    return new Function("tick",source+"\nreturn {pose,wrap,pullPose,capsuleFits};")(tick);
}
function randomCases(api,n,seed=0x8343){
    const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296),rows=[];
    for(let i=0;i<n;i++){
        const count=1+Math.floor(rnd()*12),w=30+rnd()*1200,h=9+rnd()*200,index=rnd()*(count+1)-1,stretch=rnd()*.25;
        rows.push([api.pose(index,count,w,stretch,i%2===0),w,h,Math.max(.1,w/count-8),Math.max(.1,h-8),
            i%3===0?0:rnd(),(rnd()-.5)*40,(rnd()-.5)*40]);
    }
    return rows;
}
function* grid(api){
    for(const count of [1,2,3,7,12])for(const w of [48,144,400,1024])for(const h of [12,48,80])
    for(const rtl of [false,true])for(let i=0;i<=80;i++)for(const distance of [0,.25,.75,1,2])
    for(const [dx,dy] of [[-6,-6],[6,6],[-6,6],[6,-6],[0,0]])
        yield [api.pose((count-1)*i/80,count,w,.035,rtl),w,h,Math.max(0,w/count-8),h-8,distance,dx,dy];
}
function cornerCases(api){
    return Array.from({length:3000},(_,i)=>{
        const count=1+i%7,w=300+(i%17)*3,h=48,rtl=i%2===0,index=i%3===0?0:count-1;
        return [api.pose(index,count,w,.035,rtl),w,h,w/count-8,h-8,0,i%2?6:-6,i%4<2?-6:6];
    });
}
module.exports={load,randomCases,grid,cornerCases};
