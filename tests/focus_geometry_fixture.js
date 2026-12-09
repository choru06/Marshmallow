// SPDX-License-Identifier: MIT
// Deterministic mapped items: both transformed and ordinary clipped controls.
function workloads(){
    let seed=927245;
    const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/2**32;};
    const ri=(lo,hi)=>Math.floor(lo+(hi-lo+1)*random());
    const canvas={visible:true};
    function item(parent,x,y,w,h,mode,clip){
        let map=(u,v)=>({x:x+u,y:y+v});
        if(mode===1)map=(u,v)=>({x:x-u,y:y+v});
        if(mode===2)map=(u,v)=>({x:x+v,y:y+u});
        if(mode===3)map=(u,v)=>({x:x+u+v*.25,y:y+v-u*.125});
        if(mode===4)map=(u,v)=>({x:x+u*.6-v*.8,y:y+u*.8+v*.6});
        return {parent,width:w,height:h,visible:true,clip,mapToItem:(_,u,v)=>map(u,v)};
    }
    const mixed=[];
    for(let i=0;i<25000;i++){
        let parent=canvas;
        const depth=ri(0,5);
        for(let j=0;j<depth;j++)parent=item(parent,ri(-100,100),ri(-100,100),ri(1,500),ri(1,500),ri(0,4),random()<.75);
        const child=item(parent,ri(-150,150),ri(-150,150),ri(1,200),ri(1,200),ri(0,4),false);
        const left=ri(-150,100),right=left+ri(1,500);
        mixed.push([child,canvas,left,right]);
    }
    const contained=[];
    for(let i=0;i<1000;i++){
        let parent=canvas;
        for(let j=0;j<1+i%4;j++)parent=item(parent,-20,-50,500,2000,0,true);
        contained.push([item(parent,10+i%80,100+i%600,48,48,0,false),canvas,0,400]);
    }
    const direct=contained.map(([child,canvas,left,right])=>[{...child,parent:canvas},canvas,left,right]);
    const caret=mixed.slice(0,5000).map(([child,canvas,left,right],i)=>[{...child,cursorRectangle:{x:i%20-5,y:i%30-5,width:2,height:12}},canvas,left,right]);
    return {mixed,contained,direct,caret};
}
module.exports=workloads;
