// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const I=require("./qml_js_loader")("SettingIntent.js");
test("timezone search uses independent case-insensitive words without changing source",()=>{
    const zones=["UTC","Asia/Seoul","Asia/Tokyo","America/New_York","America/Port-au-Prince"];
    for(const [q,want] of [["",zones],["ASIA SEOUL",["Asia/Seoul"]],["new york",["America/New_York"]],["port au prince",["America/Port-au-Prince"]],["Asia/Tokyo",["Asia/Tokyo"]],["asia york",[]]])
        assert.deepEqual(Array.from(I.matchingZones(zones,q)),want);
    assert.equal(zones.length,5);
});
test("a release can commit only the currently displayed intent",()=>{
    for(const generation of [0,1,2])
        for(const kind of ["zone","ntp","magnifier"])
            for(const target of ["1","2","on","off","Asia/Seoul"])
                for(const current of ["1","2","on","off","UTC"])
                    for(const allowed of [true,false]){
                        const token=I.intent(generation,kind,target,current,allowed);
                        assert.equal(I.accepts(token,token,false),allowed);
                        assert.equal(I.accepts("",token,false),allowed);
                        assert.equal(I.accepts(token,token,true),false);
                        if(allowed) {
                            assert.equal(I.accepts(token,I.intent(generation+1,kind,target,current,true),false),false);
                            assert.equal(I.accepts(token,I.intent(generation,kind,target,current+"!",true),false),false);
                            assert.equal(I.accepts(token,I.intent(generation,kind,target+"!",current,true),false),false);
                        }
                    }
});
