// SPDX-License-Identifier: MIT
function load(source,MapClass=Map) {
    return new Function("Map",source.replace(/^\.pragma library\s*/m,"")+"\nreturn {keyedPatch,syncKeyed,identityRecords};")(MapClass);
}
function random(seed=4138){
    const rnd=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
    function shuffle(values){const a=values.slice();for(let i=a.length-1;i>0;i--){const j=Math.floor(rnd()*(i+1));[a[i],a[j]]=[a[j],a[i]];}return a;}
    return {rnd,shuffle};
}
function* cases(stream=random()){
    const {rnd,shuffle}=stream;
    for(let k=0;k<15000;k++){
        const ids=Array.from({length:k%40},(_,i)=>"k"+i);
        const a=shuffle(ids).filter(()=>rnd()>.2),b=shuffle(ids.concat("new"+k)).filter(()=>rnd()>.2);
        if(k%5===0&&a.length)a.push(a[0]);if(k%7===0&&b.length)b.push(b[0]);
        yield [a,b];
    }
    for(let k=0;k<20;k++){
        const a=Array.from({length:4096+k*200},(_,i)=>"k"+i);
        yield [a,shuffle(a).filter(()=>rnd()>.04).concat("new")];
    }
}
module.exports={load,random,cases};
