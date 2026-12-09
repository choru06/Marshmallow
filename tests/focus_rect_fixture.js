// SPDX-License-Identifier: MIT
function load(source, tick) {
    source=source.replace(/^\.pragma library\s*/m,"");
    if(tick) source=source.replace("function cross(a,b,p) {","function cross(a,b,p) { tick();");
    return new Function("tick",source+"\nreturn {clipPolygon,visibleBounds,reveal,editBounds};")(tick);
}
const canvas={visible:true};
function box(parent,x,y,w,h,rot,mirror,clip) {
    const c=Math.cos(rot),s=Math.sin(rot);
    return {visible:true,parent,width:w,height:h,clip,
        mapToItem:(_,a,b)=>({x:x+(mirror?-a:a)*c-b*s,y:y+(mirror?-a:a)*s+b*c})};
}
function equivalent(a,b) {
    return a===null?b===null:b!==null&&Math.abs(a.top-b.top)<1e-8&&Math.abs(a.bottom-b.bottom)<1e-8;
}
function rect(x,y,w,h) {return [{x,y},{x:x+w,y},{x:x+w,y:y+h},{x,y:y+h}];}
function cases() {
    const p=box(canvas,0,0,400,400,0,false,true),q=box(p,20,20,300,300,0,false,true),z=box(q,35,50,200,250,0,false,true);
    return [0,.14].map(rot=>Array.from({length:256},(_,i)=>box(z,i-100,i-50,140,140,rot,i%2===0,false)));
}
module.exports={load,canvas,box,equivalent,rect,cases};
