// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const logic = require("./qml_js_loader")("OutputTestLogic.js");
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

test("only a completed, supported channel may record explicit hearing feedback",()=>{
    const initial=logic.freshResults();
    assert.deepEqual(JSON.parse(JSON.stringify(initial)),{left:"untested",right:"untested",both:"untested"});
    const left=logic.recordResult(initial,"left","heard",true);
    assert.equal(left.left,"heard");
    assert.equal(initial.left,"untested");
    const right=logic.recordResult(left,"right","not-heard",true);
    assert.equal(right.right,"not-heard");
    assert.equal(right.left,"heard");
    assert.equal(logic.recordResult(right,"left","heard",false),right);
    assert.equal(logic.recordResult(right,"both","invented",true),right);
    assert.equal(logic.recordResult(right,"__proto__","heard",true),right);
    const retry=logic.clearResult(right,"left",true);
    assert.equal(retry.left,"untested");
    assert.equal(retry.right,"not-heard");
    assert.equal(logic.clearResult(retry,"right",false),retry);
    assert.equal(logic.recordResult(retry,"both","heard",false).both,"heard");
});

test("a hardware serial must identify exactly one output in the live inventory",()=>{
    const other={...sink,properties:{...sink.properties,"object.serial":"42"}};
    const alias={...other,properties:{...other.properties,"object.serial":42}};
    assert.equal(logic.target(true,[other,sink],other,false),"42");
    for(const outputs of [[other,alias],[alias,other],[other,other]])
        assert.equal(logic.target(true,outputs,other,false),"");
    assert.equal(logic.target(true,[other,{...alias,ready:false}],other,false),"");
    assert.equal(logic.target(true,[other],other,true),"");
});
test("a playback target must retain both its live object and serial",()=>{
    const serial=sink.properties["object.serial"];
    assert.equal(logic.playbackTargetMatches(sink,serial,sink,serial),true);
    assert.equal(logic.playbackTargetMatches(sink,serial,{...sink},serial),false);
    assert.equal(logic.playbackTargetMatches(sink,serial,sink,"42"),false);
    assert.equal(logic.playbackTargetMatches(sink,serial,null,serial),false);
    assert.equal(logic.playbackTargetMatches(null,"",null,""),false);
});

test("speaker diagnostics reject serial collisions outside the filtered output list",()=>{
    const alias={ready:false,properties:{"object.serial":sink.properties["object.serial"]}};
    const other={ready:false,properties:{"object.serial":"42"}};
    assert.equal(logic.target(true,[sink],sink,null,[sink,other]),sink.properties["object.serial"]);
    assert.equal(logic.target(true,[sink],sink,null,[sink,alias]),"");
    assert.equal(logic.target(true,[sink],sink,null,[alias,sink]),"");
    assert.equal(logic.target(true,[sink],sink,null,[other]),"");
    const selected={...sink,properties:{...sink.properties,"object.serial":"42"}};
    const numeric={properties:{"object.serial":42}};
    assert.equal(logic.target(true,[selected],selected,null,[selected,numeric]),"");
});
