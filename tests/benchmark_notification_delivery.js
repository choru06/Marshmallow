// SPDX-License-Identifier: MIT
// node tests/benchmark_notification_delivery.js /tmp/NotificationPolicy-old.js
const fs=require("node:fs"),path=require("node:path"),assert=require("node:assert/strict");
const {load,records}=require("./notification_delivery_fixture");
const before=load(fs.readFileSync(process.argv[2],"utf8"));
const after=load(fs.readFileSync(path.join(__dirname,"../companion-shell/NotificationPolicy.js"),"utf8"));
function measure(api,size,rounds){
    const {notes,order,targets}=records(api,size);
    let count=0,t=Date.now();
    for(let j=0;j<rounds;j++)count+=Object.keys(api.markUnread(notes,order,order,targets)).length;
    assert.equal(count,0);return Date.now()-t;
}
for(const [size,rounds] of [[100,2000],[1000,100]]){
    const pairs=[];
    for(let i=0;i<5;i++){
        let a,b;if(i%2){b=measure(after,size,rounds);a=measure(before,size,rounds)}
        else{a=measure(before,size,rounds);b=measure(after,size,rounds)}
        pairs.push([a,b]);
    }
    console.log(JSON.stringify({size,rounds,pairs}));
}
