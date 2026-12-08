// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const logic = vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../companion-shell/OutputTestLogic.js"),"utf8")
    .replace(/^\.pragma library\s*$/m,"")+"\n({target,stereo,allowedMode})");
const sink = {ready:true,isSink:true,isStream:false,audio:{muted:false},
    properties:{"media.class":"Audio/Sink","device.api":"alsa","object.serial":"18446744073709551615",
        "audio.position":"[ FL, FR ]","audio.channels":"2"}};
test("exact live hardware output and serial are required",()=>{
    const target=(s,outputs=[s],pending=null,ready=true)=>logic.target(ready,outputs,s,pending);
    assert.equal(target(sink),"18446744073709551615");
    assert.equal(target(sink,[{...sink}]),"");
    assert.equal(target(sink,[sink],{}),"");
    assert.equal(target(sink,[sink],null,false),"");
    for(const x of [{...sink,ready:false},{...sink,isSink:false},{...sink,isStream:true},
        {...sink,audio:{muted:true}},{...sink,properties:{"object.serial":"15"}}]) assert.equal(target(x),"");
    for(const raw of ["0","01","auto","18446744073709551616",1.1,Number.MAX_SAFE_INTEGER+1])
        assert.equal(target({...sink,properties:{...sink.properties,"object.serial":raw}}),"");
});
test("only observed front-left/right stereo permits individual tests",()=>{
    assert.equal(logic.stereo(sink),true);
    for(const pos of [["FL","FR"],"[FL,FR]","[ FL FR ]"])
        assert.equal(logic.stereo({...sink,properties:{...sink.properties,"audio.position":pos}}),true);
    for(const pos of [undefined,"stereo",["FR","FL"],"[ MONO ]","[ FL, FR, FC ]","[ FL FR ] extra"])
        assert.equal(logic.stereo({...sink,properties:{...sink.properties,"audio.position":pos}}),false);
    assert.equal(logic.stereo({...sink,properties:{...sink.properties,"audio.channels":"1"}}),false);
    assert.equal(logic.allowedMode("left",false),false);
    assert.equal(logic.allowedMode("right",true),true);
    assert.equal(logic.allowedMode("both",false),true);
    assert.equal(logic.allowedMode("auto",true),false);
});
