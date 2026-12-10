const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const qml=fs.readFileSync(path.join(__dirname,"../qml/Calendar.qml"),"utf8");
const source=qml.slice(qml.indexOf("    function sameGrid("),qml.indexOf("    Component.onCompleted:"));
const binding=(name,fallback)=>qml.match(new RegExp("readonly property (?:bool|string|var) "+name+": ([^\\n]+)"))?.[1]||fallback;
const scope=(day,weekly)=>JSON.stringify([day,weekly]);
const day=(iso,count=1)=>({iso,number:Number(iso.slice(8)),allowed:true,inMonth:true,count});
const days=[day("2026-12-07"),day("2026-12-08")], january=[day("2027-01-04"),day("2027-01-05")];
const event={id:"a",title:"old",revision:1,occurrenceDay:days[0].iso};
const data=(days,events)=>({ok:true,value:{days,events,label:days[0].iso.slice(0,7),limited:false}});
const bad={ok:false,error:"read failure"};
function model(responses,initial=true) {
    const s={selectedDay:"2026-12-07",weekly:false,steppingMonth:false,preferredMonthDay:7,
        snapshot:initial?data(days,[event]).value:{days:[],events:[],label:""},
        snapshotScope:initial?scope("2026-12-07",false):"",gridDays:initial?days:[],statusText:"",viewError:"",
        requests:[],qsTr:s=>s};
    s.host={calendarAvailable:true,calendarView:(d,w)=>{s.requests.push(["view",d,w]);return responses.shift();},
        calendarDays:(d,w)=>{s.requests.push(["days",d,w]);return d.startsWith("2027")?january:days;}};
    for(const [name,fallback] of [["currentScope","JSON.stringify([selectedDay,weekly])"],["viewReady","true"],["displayedEvents","snapshot.events"]]){
        Object.defineProperty(s,name,{get:new Function("s","with(s){return "+binding(name,fallback)+";}").bind(null,s)});
    }
    const f=new Function("s","with(s){"+source+";return {sameGrid,refresh,select,changeView};}")(s);
    Object.assign(s,f);
    return s;
}
test("a transient same-day read failure preserves date delegates and read-only agenda",()=>{
    const s=model([bad,data(days,[{...event,title:"updated",revision:2}])]);
    const grid=s.gridDays, observed=s.snapshot;
    assert.equal(s.refresh(),false);
    assert.equal(s.gridDays,grid);
    assert.equal(s.snapshot,observed);
    assert.deepEqual(s.displayedEvents,[event]);
    assert.equal(s.viewReady,false);
    assert.equal(s.viewError,bad.error);
    assert.equal(s.refresh(),true);
    assert.equal(s.gridDays,grid);
    assert.equal(s.viewReady,true);
    assert.equal(s.viewError,"");
    assert.equal(s.displayedEvents[0].revision,2);
});
test("a different selected day never displays the preceding day's agenda",()=>{
    const s=model([bad,data(days,[{...event,occurrenceDay:"2026-12-08"}])]);
    const grid=s.gridDays;
    s.select("2026-12-08");
    assert.equal(s.selectedDay,"2026-12-08");
    assert.equal(s.gridDays,grid);
    assert.deepEqual(s.displayedEvents,[]);
    assert.equal(s.viewReady,false);
    assert.equal(s.refresh(),true);
    assert.equal(s.displayedEvents[0].occurrenceDay,"2026-12-08");
});
test("civil grid navigation still works with an unavailable store",()=>{
    const s=model([bad,bad,bad,data(january,[])],false);
    s.host.calendarAvailable=false;
    assert.equal(s.refresh(),false);
    assert.deepEqual(s.gridDays,days);
    assert.equal(s.viewReady,false);
    s.select("2027-01-04");
    assert.deepEqual(s.gridDays,january);
    assert.deepEqual(s.displayedEvents,[]);
    s.changeView(true);
    assert.equal(s.weekly,true);
    assert.deepEqual(s.gridDays,january);
    s.host.calendarAvailable=true;
    assert.equal(s.refresh(),true);
    assert.equal(s.viewReady,true);
    assert.deepEqual(s.displayedEvents,[]);
});
test("a successful refresh does not invoke the fallback or rebuild a stable grid",()=>{
    const s=model([data(days,[event]),data(days,[])]);
    const grid=s.gridDays;
    assert.equal(s.refresh(),true);
    assert.equal(s.refresh(),true);
    assert.equal(s.gridDays,grid);
    assert.deepEqual(s.requests,[["view","2026-12-07",false],["view","2026-12-07",false]]);
    assert.deepEqual(s.displayedEvents,[]);
});
test("previous action feedback does not replace the read error",()=>{
    const s=model([bad,bad,data(days,[])]);
    s.statusText="saved";
    assert.equal(s.refresh(),false);
    assert.equal(s.statusText,"saved");
    assert.equal(s.viewError,bad.error);
    assert.equal(s.refresh(),false);
    assert.equal(s.statusText,"saved");
    assert.equal(s.refresh(),true);
    assert.equal(s.statusText,"");
    assert.equal(s.viewError,"");
});
