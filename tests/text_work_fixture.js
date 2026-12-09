// SPDX-License-Identifier: MIT
function random(seed){
    return n=>((seed=Math.imul(seed,1664525)+1013904223>>>0)>>>8)%n;
}
const variants=[""," ","frame2","frame02","Frame2","frame10","e\u03012","é2","한글10","한글2","000","00","0","1"+"0".repeat(200),"9".repeat(200),"😀","𐐀2","𐐨2","\r"];
function* sortCases(rnd=random(927411)){
    for(let k=0;k<5000;k++)
        yield Array.from({length:k%260},()=>variants[rnd(variants.length)]+(k%3?String(rnd(11)):""));
}
function* previewCases(rnd=random(21503)){
    const units=["a","한","\n","\r","\r\n","😀","\ud800","\udc00","e\u0301"];
    for(let i=0;i<10000;i++){
        let text="x".repeat(1950+rnd(101));
        for(let j=0;j<40;j++)text+=units[rnd(units.length)];
        if(i%2)text="a\n".repeat(rnd(24))+text;
        yield text;
    }
}
function sortBench(){
    const rnd=random(927411);
    for(const _ of sortCases(rnd)){}
    return [
        ["duplicate-heavy",Array.from({length:12000},()=>variants[rnd(11)]),35],
        ["blank-heavy",Array.from({length:60000},(_,i)=>i%16?"":"1"),12],
        ["unique",Array.from({length:5000},(_,i)=>"frame"+String(5000-i)),35],
        ["shuffled-unique",Array.from({length:5000},(_,i)=>"frame"+String((i*2393)%5000)),35],
        ["moderate",Array.from({length:5000},(_,i)=>"asset"+String(rnd(500))),35],
        ["small",Array.from({length:50},()=>variants[rnd(11)]),2000]
    ];
}
function previewBench(){
    return [["no-break","x".repeat(100000),10000],["far-break","한".repeat(99999)+"\n",10000],
        ["short","한글😀\r\nx",100000],["many-breaks","x\n".repeat(50000),10000]];
}
module.exports={sortCases,previewCases,sortBench,previewBench};
